"""Static Python code analyzer using the `ast` module for beginner mistake detection."""

from __future__ import annotations

import ast
import builtins
import re
from dataclasses import asdict, dataclass
from typing import Any

BUILTIN_NAMES = frozenset(dir(builtins))


@dataclass
class CodeIssue:
    """Structured representation of a detected beginner coding mistake."""

    title: str
    line: int
    explanation: str
    hint: str
    suggestion: str
    severity: str = "warning"  # "error" or "warning"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _analyze_syntax_error(code: str, exc: SyntaxError) -> list[CodeIssue]:
    """Translate Python SyntaxError/IndentationError into beginner-friendly feedback."""
    line_no = exc.lineno or 1
    lines = code.splitlines()
    bad_line = lines[line_no - 1].strip() if 0 < line_no <= len(lines) else ""
    msg = (exc.msg or "Invalid Python syntax").lower()

    if isinstance(exc, IndentationError) or "indent" in msg or "unexpected indent" in msg:
        return [
            CodeIssue(
                title="Incorrect Indentation",
                line=line_no,
                explanation=(
                    "Python uses spaces at the start of a line to group code blocks "
                    "(such as inside `if`, `for`, `while`, or `def`). The indentation on this line does not match."
                ),
                hint="Check that lines inside a block are indented by 4 spaces, and lines outside return to the previous level.",
                suggestion="Align this line with 4 spaces per block level (avoid mixing tabs and spaces).",
                severity="error",
            )
        ]

    # Assignment vs comparison inside if / elif / while
    if re.match(r"^(if|elif|while)\b.*[^=!<>]=[^=]", bad_line):
        return [
            CodeIssue(
                title="Assignment (=) Used Instead of Comparison (==)",
                line=line_no,
                explanation=(
                    "In Python, `=` assigns a value to a variable, whereas `==` checks whether two values are equal."
                ),
                hint="Inside an `if`, `elif`, or `while` condition, you want to compare values, not assign them.",
                suggestion="Replace `=` with `==` in your condition.",
                severity="error",
            )
        ]

    if "expected ':'" in msg or (
        re.match(r"^(if|elif|else|for|while|def)\b", bad_line) and not bad_line.endswith(":")
    ):
        return [
            CodeIssue(
                title="Missing Colon (:)",
                line=line_no,
                explanation="Statements like `if`, `else`, `for`, `while`, and `def` must end with a colon `:`.",
                hint="Look at the end of this line—Python expects `:` before starting the indented block.",
                suggestion=f"Add `:` at the end of line {line_no}.",
                severity="error",
            )
        ]

    return [
        CodeIssue(
            title="Syntax Error",
            line=line_no,
            explanation=f"Python could not understand this line ({exc.msg}).",
            hint="Check for missing parentheses `()`, quotes, colons `:`, or misspelled keywords near this line.",
            suggestion="Review the punctuation and keywords on this line and the line just above it.",
            severity="error",
        )
    ]


class _BeginnerASTVisitor(ast.NodeVisitor):
    """AST visitor that detects common beginner Python mistakes."""

    def __init__(self) -> None:
        self.issues: list[CodeIssue] = []
        # Scope stack: each scope maps variable name -> first defined line
        self.scopes: list[dict[str, int]] = [{}]
        # Track variable reads per scope
        self.used_in_scope: list[set[str]] = [set()]

    def _define(self, name: str, line: int) -> None:
        if name not in self.scopes[-1]:
            self.scopes[-1][name] = line

    def _is_defined(self, name: str) -> bool:
        if name in BUILTIN_NAMES:
            return True
        return any(name in scope for scope in reversed(self.scopes))

    def _mark_used(self, name: str) -> None:
        for scope, used in zip(reversed(self.scopes), reversed(self.used_in_scope)):
            if name in scope:
                used.add(name)
                return

    def _collect_target_names(self, target: ast.AST, line: int) -> None:
        if isinstance(target, ast.Name):
            if target.id in BUILTIN_NAMES:
                self.issues.append(
                    CodeIssue(
                        title=f"Shadowing Built-in Name '{target.id}'",
                        line=line,
                        explanation=f"`{target.id}` is a built-in Python function/type. Overwriting it can break later code.",
                        hint=f"Choose a descriptive variable name other than `{target.id}`.",
                        suggestion=f"Rename `{target.id}` to something like `my_{target.id}` or `result`.",
                        severity="warning",
                    )
                )
            self._define(target.id, line)
        elif isinstance(target, (ast.Tuple, ast.List)):
            for elt in target.elts:
                self._collect_target_names(elt, line)
        elif isinstance(target, ast.Starred):
            self._collect_target_names(target.value, line)

    def _check_unused_current_scope(self, is_module: bool = False) -> None:
        defined = self.scopes[-1]
        used = self.used_in_scope[-1]
        for name, line in defined.items():
            if name.startswith("_"):
                continue
            if name not in used:
                # Ignore top-level function definitions if module-level
                self.issues.append(
                    CodeIssue(
                        title=f"Unused Variable '{name}'",
                        line=line,
                        explanation=f"The variable `{name}` is assigned on line {line} but never used anywhere.",
                        hint="Check if you meant to print it, return it, or use it in a calculation.",
                        suggestion=f"Use `{name}` in your logic/output or remove it if it is not needed.",
                        severity="warning",
                    )
                )

    def visit_Module(self, node: ast.Module) -> None:
        self.generic_visit(node)
        self._check_unused_current_scope(is_module=True)

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            name = alias.asname or alias.name.split(".")[0]
            self._define(name, node.lineno)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        for alias in node.names:
            name = alias.asname or alias.name
            if name != "*":
                self._define(name, node.lineno)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._define(node.name, node.lineno)
        self._mark_used(node.name)  # Avoid flagging defined functions as unused variables

        self.scopes.append({})
        self.used_in_scope.append(set())
        for arg in node.args.posonlyargs + node.args.args + node.args.kwonlyargs:
            self._define(arg.arg, node.lineno)
        if node.args.vararg:
            self._define(node.args.vararg.arg, node.lineno)
        if node.args.kwarg:
            self._define(node.args.kwarg.arg, node.lineno)

        for stmt in node.body:
            self.visit(stmt)

        self._check_missing_return(node)
        self._check_unused_current_scope()
        self.scopes.pop()
        self.used_in_scope.pop()

    def _check_missing_return(self, node: ast.FunctionDef) -> None:
        has_return = any(isinstance(n, ast.Return) for n in ast.walk(node))
        has_print = any(
            isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "print"
            for n in ast.walk(node)
        )
        if not has_return and not has_print:
            self.issues.append(
                CodeIssue(
                    title=f"Missing Return Statement in '{node.name}'",
                    line=node.lineno,
                    explanation=f"Function `{node.name}` does not have a `return` statement, so it will return `None`.",
                    hint="Functions usually send back a result using `return`.",
                    suggestion=f"Add a `return <value>` statement at the end of `{node.name}`.",
                    severity="warning",
                )
            )
        elif has_return:
            # Check if an `if` block returns on one branch without returning at the end
            last_stmt = node.body[-1] if node.body else None
            if isinstance(last_stmt, ast.If) and not last_stmt.orelse:
                if any(isinstance(n, ast.Return) for n in last_stmt.body):
                    self.issues.append(
                        CodeIssue(
                            title=f"Possible Missing Return Path in '{node.name}'",
                            line=last_stmt.lineno,
                            explanation=(
                                f"Inside `{node.name}`, `return` is only inside an `if` block. "
                                "If the condition is False, the function will return `None`."
                            ),
                            hint="Make sure every possible path in the function returns a value.",
                            suggestion="Add an `else:` branch or a fallback `return` after the `if` block.",
                            severity="warning",
                        )
                    )

    def visit_Assign(self, node: ast.Assign) -> None:
        self.visit(node.value)
        # Detect assigning return value of in-place list methods like list.append() or list.sort()
        if isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Attribute):
            method = node.value.func.attr
            if method in {"append", "extend", "insert", "remove", "sort", "reverse", "clear"}:
                self.issues.append(
                    CodeIssue(
                        title=f"Assigning In-Place List Method '.{method}()'",
                        line=node.lineno,
                        explanation=(
                            f"`.{method}()` modifies the list in place and returns `None`. "
                            "Assigning its result overwrites your list with `None`."
                        ),
                        hint="Call the method on its own line without `=` assignment.",
                        suggestion=f"Write `my_list.{method}(...)` directly instead of `my_list = my_list.{method}(...)`.",
                        severity="warning",
                    )
                )
        for target in node.targets:
            self._collect_target_names(target, node.lineno)
            self._visit_target_subscripts(target)

    def visit_AugAssign(self, node: ast.AugAssign) -> None:
        if isinstance(node.target, ast.Name):
            if not self._is_defined(node.target.id):
                self.issues.append(
                    CodeIssue(
                        title=f"Undefined Variable '{node.target.id}'",
                        line=node.lineno,
                        explanation=f"`{node.target.id}` is updated with an augmented assignment before it was defined.",
                        hint="Initialize the variable (for example, `count = 0`) before adding to it.",
                        suggestion=f"Add `{node.target.id} = 0` (or initial value) before line {node.lineno}.",
                        severity="error",
                    )
                )
            else:
                self._mark_used(node.target.id)
        else:
            self.visit(node.target)
        self.visit(node.value)

    def _visit_target_subscripts(self, target: ast.AST) -> None:
        if isinstance(target, ast.Subscript):
            self.visit(target.value)
            self.visit(target.slice)

    def visit_For(self, node: ast.For) -> None:
        self.visit(node.iter)
        # Detect `for i in len(x):` mistake
        if (
            isinstance(node.iter, ast.Call)
            and isinstance(node.iter.func, ast.Name)
            and node.iter.func.id == "len"
        ):
            self.issues.append(
                CodeIssue(
                    title="Iterating Over 'len(...)' Instead of 'range(len(...))'",
                    line=node.lineno,
                    explanation="`len(...)` returns a single integer, which cannot be looped over directly.",
                    hint="Use `range(len(...))` to loop over indices, or loop directly over the collection.",
                    suggestion="Change `for i in len(items):` to `for i in range(len(items)):` or `for item in items:`.",
                    severity="error",
                )
            )
        # Detect invalid static `range(...)` bounds
        if (
            isinstance(node.iter, ast.Call)
            and isinstance(node.iter.func, ast.Name)
            and node.iter.func.id == "range"
        ):
            self._check_range_call(node.iter)

        self._collect_target_names(node.target, node.lineno)
        for stmt in node.body:
            self.visit(stmt)
        for stmt in node.orelse:
            self.visit(stmt)

    def _check_range_call(self, call: ast.Call) -> None:
        args = call.args
        const_vals: list[int] = []
        for arg in args:
            if isinstance(arg, ast.Constant) and isinstance(arg.value, int):
                const_vals.append(arg.value)
            elif (
                isinstance(arg, ast.UnaryOp)
                and isinstance(arg.op, ast.USub)
                and isinstance(arg.operand, ast.Constant)
                and isinstance(arg.operand.value, int)
            ):
                const_vals.append(-arg.operand.value)
            else:
                return  # Dynamic bounds

        if len(const_vals) == 1 and const_vals[0] <= 0:
            self.issues.append(
                CodeIssue(
                    title="Empty Loop Range",
                    line=call.lineno,
                    explanation=f"`range({const_vals[0]})` produces 0 iterations, so the loop body will never run.",
                    hint="Make sure the stop value of `range()` is greater than 0.",
                    suggestion=f"Use a positive stop value in `range(...)`.",
                    severity="warning",
                )
            )
        elif len(const_vals) >= 2:
            start, stop = const_vals[0], const_vals[1]
            step = const_vals[2] if len(const_vals) >= 3 else 1
            if step == 0:
                self.issues.append(
                    CodeIssue(
                        title="Zero Step in range()",
                        line=call.lineno,
                        explanation="`range()` step cannot be 0; Python will raise a `ValueError`.",
                        hint="Use a non-zero step such as `1` or `-1`.",
                        suggestion="Change the third argument of `range()` to a non-zero integer.",
                        severity="error",
                    )
                )
            elif (step > 0 and start >= stop) or (step < 0 and start <= stop):
                self.issues.append(
                    CodeIssue(
                        title="Incorrect Loop Range Bounds",
                        line=call.lineno,
                        explanation=(
                            f"`range({start}, {stop}, {step})` will never execute because "
                            "the start and stop values move in the wrong direction for the step."
                        ),
                        hint="Remember `range(start, stop)` stops before `stop`. For counting down, pass `-1` as the step.",
                        suggestion=f"Check your `start` ({start}), `stop` ({stop}), and `step` ({step}) values.",
                        severity="warning",
                    )
                )

    def visit_If(self, node: ast.If) -> None:
        self._check_condition(node.test)
        self.generic_visit(node)

    def visit_While(self, node: ast.While) -> None:
        self._check_condition(node.test)
        self.generic_visit(node)

    def _check_condition(self, test: ast.AST) -> None:
        # Detect `if x == 1 or 2:` where right side of `or` is a constant literal
        if isinstance(test, ast.BoolOp) and isinstance(test.op, ast.Or):
            for val in test.values[1:]:
                if isinstance(val, ast.Constant) and bool(val.value):
                    self.issues.append(
                        CodeIssue(
                            title="Incorrect Condition with 'or'",
                            line=test.lineno,
                            explanation=(
                                f"Writing `or {val.value!r}` is always True in Python because non-empty "
                                "values are truthy. Python does not repeat the left-hand comparison automatically."
                            ),
                            hint="Write out the full comparison on both sides of `or`.",
                            suggestion=f"Use `x == a or x == {val.value!r}` instead of `x == a or {val.value!r}`.",
                            severity="warning",
                        )
                    )

    def visit_Expr(self, node: ast.Expr) -> None:
        # Detect standalone comparison like `x == 5` used where `x = 5` was intended
        if isinstance(node.value, ast.Compare):
            self.issues.append(
                CodeIssue(
                    title="Comparison (==) Used Instead of Assignment (=)",
                    line=node.lineno,
                    explanation=(
                        "This line compares two values with `==` but does not store or use the result. "
                        "Did you mean to assign a value with `=`?"
                    ),
                    hint="Use a single `=` to store a value in a variable.",
                    suggestion="Replace `==` with `=` if you intended to assign a variable.",
                    severity="warning",
                )
            )
        self.generic_visit(node)

    def visit_ListComp(self, node: ast.ListComp) -> None:
        self.scopes.append({})
        self.used_in_scope.append(set())
        for gen in node.generators:
            self.visit(gen.iter)
            self._collect_target_names(gen.target, node.lineno)
            for cond in gen.ifs:
                self.visit(cond)
        self.visit(node.elt)
        self.scopes.pop()
        self.used_in_scope.pop()

    def visit_Name(self, node: ast.Name) -> None:
        if isinstance(node.ctx, ast.Load):
            if not self._is_defined(node.id):
                self.issues.append(
                    CodeIssue(
                        title=f"Undefined Variable '{node.id}'",
                        line=node.lineno,
                        explanation=f"`{node.id}` is used on line {node.lineno}, but it has not been defined yet.",
                        hint="Check for typos in the variable name or make sure you assign it before using it.",
                        suggestion=f"Define `{node.id} = ...` above line {node.lineno} or fix its spelling.",
                        severity="error",
                    )
                )
            else:
                self._mark_used(node.id)


def analyze_python_code(code: str) -> list[dict[str, Any]]:
    """Run static AST analysis on student Python code and return detected issues."""
    if not code or not code.strip():
        return []

    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        return [issue.to_dict() for issue in _analyze_syntax_error(code, exc)]

    visitor = _BeginnerASTVisitor()
    visitor.visit(tree)

    # Deduplicate issues on the same line + title
    seen: set[tuple[int, str]] = set()
    unique: list[dict[str, Any]] = []
    for issue in visitor.issues:
        key = (issue.line, issue.title)
        if key not in seen:
            seen.add(key)
            unique.append(issue.to_dict())
    return unique
