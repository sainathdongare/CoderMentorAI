"""Isolated Python code execution engine for CodeMentor AI.

Runs student code in a separate, isolated Python subprocess with:
- Pre-execution AST safety check blocking dangerous imports/builtins
- Strict wall-clock timeout to prevent infinite loops from freezing the UI
- Captured stdout/stderr and parsed line numbers for runtime/syntax errors
"""

from __future__ import annotations

import ast
import os
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

SUPPORTED_LANGUAGES = ["Python", "JavaScript", "Java", "C", "C++"]

_LANG_COMMANDS = {
    "Python": "python",
    "JavaScript": "node",
    "Java": "javac",
    "C": "gcc",
    "C++": "g++",
}


def get_available_languages() -> list[str]:
    """Return languages whose compiler/runtime is available on this machine."""
    available = ["Python"] if sys.executable and Path(sys.executable).exists() else []
    for lang in ("JavaScript", "Java", "C", "C++"):
        cmd = _LANG_COMMANDS[lang]
        if shutil.which(cmd):
            if lang == "Java" and not shutil.which("java"):
                continue
            available.append(lang)
    return available or ["Python"]

BLOCKED_MODULES = frozenset(
    {
        "os",
        "sys",
        "subprocess",
        "shutil",
        "pathlib",
        "socket",
        "http",
        "urllib",
        "requests",
        "ctypes",
        "importlib",
        "multiprocessing",
        "threading",
        "pickle",
        "marshal",
        "pty",
        "fcntl",
        "signal",
        "webbrowser",
        "tempfile",
        "glob",
        "sqlite3",
    }
)

BLOCKED_CALLS = frozenset({"eval", "exec", "compile", "__import__", "open", "breakpoint"})


@dataclass
class ExecutionResult:
    """Result of executing a student's Python snippet."""

    success: bool
    stdout: str = ""
    stderr: str = ""
    error_type: str = ""
    error_line: int | None = None
    timed_out: bool = False
    blocked_reason: str = ""


@dataclass
class TestCaseResult:
    """Result of running a single test case."""

    index: int
    input_data: str
    expected_output: str
    actual_output: str
    passed: bool
    error: str = ""


@dataclass
class SuiteResult:
    """Aggregated result across all test cases for a question."""

    passed: bool
    passed_cases: int
    total_cases: int
    results: list[TestCaseResult] = field(default_factory=list)
    first_error: str = ""


def check_code_safety(code: str) -> str | None:
    """Return a reason string if the code contains restricted operations, else None."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        # Let normal execution/analyzer report syntax errors with line numbers.
        return None

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".")[0]
                if root in BLOCKED_MODULES:
                    return f"Importing '{root}' is disabled in the learning sandbox for safety."
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                root = node.module.split(".")[0]
                if root in BLOCKED_MODULES:
                    return f"Importing from '{root}' is disabled in the learning sandbox for safety."
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in BLOCKED_CALLS:
                return f"Calling '{node.func.id}()' is disabled in the learning sandbox for safety."
    return None


def _extract_line_number(stderr_text: str, script_name: str) -> tuple[str, int | None]:
    """Extract error type and line number from Python traceback output."""
    if not stderr_text:
        return "", None

    line_num: int | None = None
    pattern = re.compile(rf'File ".*{re.escape(script_name)}", line (\d+)')
    matches = pattern.findall(stderr_text)
    if matches:
        try:
            line_num = int(matches[-1])
        except ValueError:
            line_num = None

    error_type = ""
    lines = [ln.strip() for ln in stderr_text.strip().splitlines() if ln.strip()]
    if lines:
        last_line = lines[-1]
        if ":" in last_line:
            error_type = last_line.split(":", 1)[0].strip()
        else:
            error_type = last_line
    return error_type, line_num


def execute_python_code(
    code: str,
    stdin_data: str = "",
    timeout_seconds: float = 3.0,
) -> ExecutionResult:
    """Execute Python code in an isolated subprocess with a strict timeout."""
    if not code or not code.strip():
        return ExecutionResult(
            success=False,
            stderr="No code to run. Write your Python solution in the editor first.",
            error_type="EmptyCode",
        )

    blocked = check_code_safety(code)
    if blocked:
        return ExecutionResult(
            success=False,
            stderr=blocked,
            error_type="SandboxRestriction",
            blocked_reason=blocked,
        )

    if not sys.executable or not Path(sys.executable).exists():
        return ExecutionResult(
            success=False,
            stderr="Secure Python subprocess execution is unavailable in this environment.",
            error_type="Unavailable",
        )

    script_name = "student_code.py"
    with tempfile.TemporaryDirectory(prefix="codementor_run_") as tmp_dir:
        script_path = Path(tmp_dir) / script_name
        script_path.write_text(code, encoding="utf-8")

        env = {
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        # Preserve minimal SystemRoot on Windows so Python DLLs load properly.
        if os.name == "nt" and "SYSTEMROOT" in os.environ:
            env["SYSTEMROOT"] = os.environ["SYSTEMROOT"]

        try:
            proc = subprocess.run(
                [sys.executable, "-I", "-B", str(script_path)],
                input=stdin_data,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                cwd=tmp_dir,
                env=env,
            )
        except subprocess.TimeoutExpired:
            return ExecutionResult(
                success=False,
                stderr=(
                    f"Execution timed out after {timeout_seconds:.1f} seconds.\n"
                    "Check for an infinite loop (for example, a while loop whose condition never becomes False) "
                    "or missing input."
                ),
                error_type="TimeoutError",
                timed_out=True,
            )
        except OSError as exc:
            return ExecutionResult(
                success=False,
                stderr=f"Execution failed to start: {exc}",
                error_type="ExecutionError",
            )

        if proc.returncode == 0:
            return ExecutionResult(
                success=True,
                stdout=proc.stdout,
                stderr=proc.stderr,
            )

        err_type, err_line = _extract_line_number(proc.stderr, script_name)
        cleaned_stderr = proc.stderr.replace(str(script_path), script_name)
        return ExecutionResult(
            success=False,
            stdout=proc.stdout,
            stderr=cleaned_stderr.strip(),
            error_type=err_type or "RuntimeError",
            error_line=err_line,
        )


def _normalize_output(text: str) -> str:
    """Normalize line endings and trailing whitespace per line for fair comparison."""
    lines = [line.rstrip() for line in text.replace("\r\n", "\n").strip().splitlines()]
    return "\n".join(lines)


def _run_subprocess(
    cmd: list[str],
    *,
    stdin_data: str = "",
    timeout_seconds: float = 3.0,
    cwd: str | None = None,
    env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str] | ExecutionResult:
    """Run a subprocess with timeout handling, returning ExecutionResult on failure to launch/timeout."""
    try:
        return subprocess.run(
            cmd,
            input=stdin_data,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            cwd=cwd,
            env=env,
        )
    except subprocess.TimeoutExpired:
        return ExecutionResult(
            success=False,
            stderr=(
                f"Execution timed out after {timeout_seconds:.1f} seconds.\n"
                "Check for an infinite loop or missing input."
            ),
            error_type="TimeoutError",
            timed_out=True,
        )
    except OSError as exc:
        return ExecutionResult(
            success=False,
            stderr=f"Execution failed to start: {exc}",
            error_type="ExecutionError",
        )


def _execute_non_python_in_dir(
    tmp_dir: Path,
    code: str,
    language: str,
    stdin_data: str = "",
    timeout_seconds: float = 3.0,
) -> tuple[list[str] | None, ExecutionResult | None]:
    """Compile (if needed) and return the run command, or an ExecutionResult on compile/setup error."""
    if language == "JavaScript":
        node = shutil.which("node")
        if not node:
            return None, ExecutionResult(success=False, stderr="Node.js (`node`) is not installed.", error_type="Unavailable")
        script = tmp_dir / "solution.js"
        script.write_text(code, encoding="utf-8")
        return [node, str(script)], None

    if language == "Java":
        javac = shutil.which("javac")
        java = shutil.which("java")
        if not javac or not java:
            return None, ExecutionResult(success=False, stderr="Java JDK (`javac`/`java`) is not installed.", error_type="Unavailable")
        src = tmp_dir / "Main.java"
        src.write_text(code, encoding="utf-8")
        comp = _run_subprocess([javac, str(src)], timeout_seconds=10.0, cwd=str(tmp_dir))
        if isinstance(comp, ExecutionResult):
            return None, comp
        if comp.returncode != 0:
            err = (comp.stderr or comp.stdout).replace(str(src), "Main.java").strip()
            m = re.search(r"Main\.java:(\d+):", err)
            return None, ExecutionResult(
                success=False,
                stderr=err,
                error_type="CompilationError",
                error_line=int(m.group(1)) if m else None,
            )
        return [java, "-cp", str(tmp_dir), "Main"], None

    if language in ("C", "C++"):
        compiler_name = "gcc" if language == "C" else "g++"
        compiler = shutil.which(compiler_name)
        if not compiler:
            return None, ExecutionResult(success=False, stderr=f"`{compiler_name}` compiler is not installed.", error_type="Unavailable")
        ext = ".c" if language == "C" else ".cpp"
        src = tmp_dir / f"solution{ext}"
        exe = tmp_dir / ("solution.exe" if os.name == "nt" else "solution")
        src.write_text(code, encoding="utf-8")
        cmd = [compiler, str(src), "-o", str(exe)] if language == "C" else [compiler, "-std=c++17", str(src), "-o", str(exe)]
        comp = _run_subprocess(cmd, timeout_seconds=10.0, cwd=str(tmp_dir))
        if isinstance(comp, ExecutionResult):
            return None, comp
        if comp.returncode != 0:
            err = (comp.stderr or comp.stdout).replace(str(src), f"solution{ext}").strip()
            m = re.search(rf"solution{re.escape(ext)}:(\d+):", err)
            return None, ExecutionResult(
                success=False,
                stderr=err,
                error_type="CompilationError",
                error_line=int(m.group(1)) if m else None,
            )
        return [str(exe)], None

    return None, ExecutionResult(success=False, stderr=f"Unsupported language: {language}", error_type="UnsupportedLanguage")


def execute_code(
    code: str,
    language: str = "Python",
    stdin_data: str = "",
    timeout_seconds: float = 3.0,
) -> ExecutionResult:
    """Execute code in Python, JavaScript, Java, C, or C++ in a temporary directory with timeout."""
    if language == "Python":
        return execute_python_code(code, stdin_data=stdin_data, timeout_seconds=timeout_seconds)

    if not code or not code.strip():
        return ExecutionResult(
            success=False,
            stderr=f"No code to run. Write your {language} solution in the editor first.",
            error_type="EmptyCode",
        )

    with tempfile.TemporaryDirectory(prefix="codementor_run_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        run_cmd, err_res = _execute_non_python_in_dir(
            tmp_path, code, language, stdin_data=stdin_data, timeout_seconds=timeout_seconds
        )
        if err_res is not None:
            return err_res
        assert run_cmd is not None
        proc = _run_subprocess(run_cmd, stdin_data=stdin_data, timeout_seconds=timeout_seconds, cwd=tmp_dir)
        if isinstance(proc, ExecutionResult):
            return proc
        if proc.returncode == 0:
            return ExecutionResult(success=True, stdout=proc.stdout, stderr=proc.stderr)
        err_text = (proc.stderr or proc.stdout or f"Exited with code {proc.returncode}").strip()
        return ExecutionResult(
            success=False,
            stdout=proc.stdout,
            stderr=err_text,
            error_type="RuntimeError",
        )


def run_test_cases(
    code: str,
    test_cases: list[dict[str, Any]],
    timeout_seconds: float = 3.0,
    language: str = "Python",
) -> SuiteResult:
    """Run all test cases for a question against the student's code in any supported language."""
    if not test_cases:
        res = execute_code(code, language=language, stdin_data="", timeout_seconds=timeout_seconds)
        return SuiteResult(
            passed=res.success,
            passed_cases=1 if res.success else 0,
            total_cases=1,
            results=[
                TestCaseResult(
                    index=1,
                    input_data="",
                    expected_output="",
                    actual_output=res.stdout.strip(),
                    passed=res.success,
                    error=res.stderr,
                )
            ],
            first_error=res.stderr,
        )

    case_results: list[TestCaseResult] = []
    passed_count = 0
    first_error = ""

    if language != "Python":
        if not code or not code.strip():
            empty_err = f"No code to run. Write your {language} solution in the editor first."
            return SuiteResult(
                passed=False,
                passed_cases=0,
                total_cases=len(test_cases),
                results=[
                    TestCaseResult(
                        index=idx,
                        input_data=str(tc.get("input", "")),
                        expected_output=_normalize_output(str(tc.get("expected_output", ""))),
                        actual_output="",
                        passed=False,
                        error=empty_err,
                    )
                    for idx, tc in enumerate(test_cases, start=1)
                ],
                first_error=empty_err,
            )

        with tempfile.TemporaryDirectory(prefix="codementor_suite_") as tmp_dir:
            tmp_path = Path(tmp_dir)
            run_cmd, comp_err = _execute_non_python_in_dir(
                tmp_path, code, language, timeout_seconds=timeout_seconds
            )
            if comp_err is not None:
                return SuiteResult(
                    passed=False,
                    passed_cases=0,
                    total_cases=len(test_cases),
                    results=[
                        TestCaseResult(
                            index=idx,
                            input_data=str(tc.get("input", "")),
                            expected_output=_normalize_output(str(tc.get("expected_output", ""))),
                            actual_output="",
                            passed=False,
                            error=comp_err.stderr,
                        )
                        for idx, tc in enumerate(test_cases, start=1)
                    ],
                    first_error=comp_err.stderr,
                )

            assert run_cmd is not None
            for idx, tc in enumerate(test_cases, start=1):
                tc_input = str(tc.get("input", ""))
                expected = str(tc.get("expected_output", ""))
                proc = _run_subprocess(run_cmd, stdin_data=tc_input, timeout_seconds=timeout_seconds, cwd=tmp_dir)
                if isinstance(proc, ExecutionResult):
                    if not first_error:
                        first_error = proc.stderr
                    case_results.append(
                        TestCaseResult(
                            index=idx,
                            input_data=tc_input,
                            expected_output=_normalize_output(expected),
                            actual_output="",
                            passed=False,
                            error=proc.stderr,
                        )
                    )
                elif proc.returncode == 0:
                    actual_norm = _normalize_output(proc.stdout)
                    expected_norm = _normalize_output(expected)
                    is_pass = actual_norm == expected_norm
                    if is_pass:
                        passed_count += 1
                    case_results.append(
                        TestCaseResult(
                            index=idx,
                            input_data=tc_input,
                            expected_output=expected_norm,
                            actual_output=actual_norm,
                            passed=is_pass,
                        )
                    )
                else:
                    err_text = (proc.stderr or proc.stdout or f"Exited with code {proc.returncode}").strip()
                    if not first_error:
                        first_error = err_text
                    case_results.append(
                        TestCaseResult(
                            index=idx,
                            input_data=tc_input,
                            expected_output=_normalize_output(expected),
                            actual_output=_normalize_output(proc.stdout),
                            passed=False,
                            error=err_text,
                        )
                    )

        total = len(test_cases)
        return SuiteResult(
            passed=(passed_count == total and total > 0),
            passed_cases=passed_count,
            total_cases=total,
            results=case_results,
            first_error=first_error,
        )

    for idx, tc in enumerate(test_cases, start=1):
        tc_input = str(tc.get("input", ""))
        expected = str(tc.get("expected_output", ""))
        res = execute_python_code(code, stdin_data=tc_input, timeout_seconds=timeout_seconds)

        if res.success:
            actual_norm = _normalize_output(res.stdout)
            expected_norm = _normalize_output(expected)
            is_pass = actual_norm == expected_norm
            if is_pass:
                passed_count += 1
            case_results.append(
                TestCaseResult(
                    index=idx,
                    input_data=tc_input,
                    expected_output=expected_norm,
                    actual_output=actual_norm,
                    passed=is_pass,
                )
            )
        else:
            if not first_error:
                first_error = res.stderr
            case_results.append(
                TestCaseResult(
                    index=idx,
                    input_data=tc_input,
                    expected_output=_normalize_output(expected),
                    actual_output=_normalize_output(res.stdout),
                    passed=False,
                    error=res.stderr,
                )
            )

    total = len(test_cases)
    return SuiteResult(
        passed=(passed_count == total and total > 0),
        passed_cases=passed_count,
        total_cases=total,
        results=case_results,
        first_error=first_error,
    )
