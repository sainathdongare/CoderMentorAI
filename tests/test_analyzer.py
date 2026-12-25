"""Tests for AST static code analyzer and isolated code executor."""

from __future__ import annotations

from code_analyzer import analyze_python_code
from code_executor import execute_python_code


def test_detects_indentation_error() -> None:
    code = "if True:\nprint('hi')\n"
    issues = analyze_python_code(code)
    assert any("Indentation" in i["title"] for i in issues)


def test_detects_assignment_vs_comparison() -> None:
    code = "x = 5\nif x = 5:\n    print(x)\n"
    issues = analyze_python_code(code)
    assert any("Assignment (=)" in i["title"] for i in issues)

    code2 = "x = 5\nx == 10\nprint(x)\n"
    issues2 = analyze_python_code(code2)
    assert any("Comparison (==)" in i["title"] for i in issues2)


def test_detects_undefined_and_unused_variables() -> None:
    code = "unused_val = 10\nprint(missing_var)\n"
    issues = analyze_python_code(code)
    titles = [i["title"] for i in issues]
    assert any("Undefined Variable 'missing_var'" in t for t in titles)
    assert any("Unused Variable 'unused_val'" in t for t in titles)


def test_detects_loop_range_and_missing_return_and_list_mistake() -> None:
    code = (
        "def calc(n):\n"
        "    total = n + 1\n"
        "\n"
        "arr = [1, 2]\n"
        "arr = arr.append(3)\n"
        "for i in len(arr):\n"
        "    print(i)\n"
        "for j in range(5, 1):\n"
        "    print(j)\n"
    )
    issues = analyze_python_code(code)
    titles = " | ".join(i["title"] for i in issues)
    assert "Missing Return Statement" in titles
    assert "In-Place List Method" in titles
    assert "Iterating Over 'len(...)'" in titles
    assert "Incorrect Loop Range Bounds" in titles


def test_code_executor_safety_timeout_and_line_numbers() -> None:
    # Blocked import
    res_blocked = execute_python_code("import os\nprint(os.getcwd())\n")
    assert not res_blocked.success
    assert res_blocked.error_type == "SandboxRestriction"

    # Infinite loop timeout
    res_timeout = execute_python_code("while True:\n    pass\n", timeout_seconds=1.0)
    assert not res_timeout.success
    assert res_timeout.timed_out

    # Runtime error with line number
    res_err = execute_python_code("x = 1\ny = x / 0\n")
    assert not res_err.success
    assert res_err.error_line == 2
    assert "ZeroDivisionError" in res_err.error_type

    # Valid code
    res_ok = execute_python_code("name = input()\nprint(f'Hi {name}')\n", stdin_data="Ada\n")
    assert res_ok.success
    assert res_ok.stdout.strip() == "Hi Ada"


def test_multi_language_execution_and_grading() -> None:
    from code_executor import get_available_languages, run_test_cases

    avail = get_available_languages()
    assert "Python" in avail

    cases = [{"input": "Maya\n", "expected_output": "Welcome, Maya!"}]

    if "JavaScript" in avail:
        js_code = (
            "const fs = require('fs');\n"
            "const name = fs.readFileSync(0, 'utf8').trim();\n"
            "console.log(`Welcome, ${name}!`);\n"
        )
        assert run_test_cases(js_code, cases, language="JavaScript").passed

    if "C" in avail:
        c_code = (
            "#include <stdio.h>\n"
            "int main(void) {\n"
            "    char s[64];\n"
            "    scanf(\"%63s\", s);\n"
            "    printf(\"Welcome, %s!\\n\", s);\n"
            "    return 0;\n"
            "}\n"
        )
        assert run_test_cases(c_code, cases, language="C").passed

    if "C++" in avail:
        cpp_code = (
            "#include <iostream>\n"
            "#include <string>\n"
            "using namespace std;\n"
            "int main() {\n"
            "    string s; cin >> s;\n"
            "    cout << \"Welcome, \" << s << \"!\\n\";\n"
            "    return 0;\n"
            "}\n"
        )
        assert run_test_cases(cpp_code, cases, language="C++").passed

    if "Java" in avail:
        java_code = (
            "import java.util.*;\n"
            "public class Main {\n"
            "    public static void main(String[] args) {\n"
            "        Scanner sc = new Scanner(System.in);\n"
            "        String s = sc.next();\n"
            "        System.out.println(\"Welcome, \" + s + \"!\");\n"
            "    }\n"
            "}\n"
        )
        assert run_test_cases(java_code, cases, language="Java").passed
