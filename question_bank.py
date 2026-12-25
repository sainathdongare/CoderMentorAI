"""Original Python question bank (42 questions across 10 topics and 3 difficulty levels)."""

from __future__ import annotations

from typing import Any

TOPICS = [
    "Variables",
    "Data types",
    "Operators",
    "If-else",
    "Loops",
    "Strings",
    "Lists",
    "Tuples",
    "Dictionaries",
    "Functions",
]

DIFFICULTIES = ["Beginner", "Intermediate", "Advanced"]


def _q(
    qid: int,
    title: str,
    topic: str,
    difficulty: str,
    description: str,
    sample_input: str,
    expected_output: str,
    starter_code: str,
    test_cases: list[dict[str, str]],
    hints: list[str],
    solution_code: str,
) -> dict[str, Any]:
    return {
        "id": qid,
        "title": title,
        "topic": topic,
        "difficulty": difficulty,
        "description": description,
        "sample_input": sample_input,
        "expected_output": expected_output,
        "starter_code": starter_code,
        "test_cases": test_cases,
        "hints": hints,
        "solution_code": solution_code,
    }


QUESTIONS: list[dict[str, Any]] = [
    # ==================== VARIABLES (4) ====================
    _q(
        1,
        "Greeting Card Builder",
        "Variables",
        "Beginner",
        "Read a student's name from input, store it in a variable called `name`, and print `Welcome, <name>!`.",
        "Maya",
        "Welcome, Maya!",
        "# Read the name and print the greeting\nname = input()\n",
        [
            {"input": "Maya\n", "expected_output": "Welcome, Maya!"},
            {"input": "Liam\n", "expected_output": "Welcome, Liam!"},
        ],
        [
            "Store `input()` in a variable and combine it with `'Welcome, '` and `'!'`.",
            "Concept: Variables hold values so you can reuse them. An f-string like `f'Welcome, {name}!'` formats text cleanly.",
            "Use `name = input().strip()` and then `print(f'Welcome, {name}!')`.",
        ],
        "name = input().strip()\nprint(f'Welcome, {name}!')\n",
    ),
    _q(
        2,
        "Swap Two Values",
        "Variables",
        "Beginner",
        "Read two integers (one per line) into variables `a` and `b`. Swap their values and print `a` then `b` separated by a space.",
        "10\n25",
        "25 10",
        "a = int(input())\nb = int(input())\n# Swap a and b, then print them\n",
        [
            {"input": "10\n25\n", "expected_output": "25 10"},
            {"input": "-3\n7\n", "expected_output": "7 -3"},
        ],
        [
            "Think about how to exchange two values without losing one of them.",
            "Concept: Python supports tuple unpacking `a, b = b, a` (or using a temporary variable `temp = a`).",
            "Write `a, b = b, a` after reading the inputs, then `print(a, b)`.",
        ],
        "a = int(input())\nb = int(input())\na, b = b, a\nprint(a, b)\n",
    ),
    _q(
        3,
        "Total Bill with Tip",
        "Variables",
        "Intermediate",
        "Read a meal price (float) and tip percentage (float) on separate lines. Store the calculated total in a variable and print it rounded to 2 decimal places.",
        "50.0\n15",
        "57.50",
        "price = float(input())\ntip_percent = float(input())\n# Compute total and format to 2 decimal places\n",
        [
            {"input": "50.0\n15\n", "expected_output": "57.50"},
            {"input": "120\n10\n", "expected_output": "132.00"},
        ],
        [
            "First calculate the tip amount as `price * (tip_percent / 100)`.",
            "Concept: You can store intermediate results in variables and format floats with `f'{total:.2f}'`.",
            "Compute `total = price + price * (tip_percent / 100)` and `print(f'{total:.2f}')`.",
        ],
        "price = float(input())\ntip_percent = float(input())\ntotal = price + price * (tip_percent / 100)\nprint(f'{total:.2f}')\n",
    ),
    _q(
        4,
        "Running Balance Tracker",
        "Variables",
        "Intermediate",
        "Start with `balance = 100`. Read three integer transactions (positive for deposit, negative for withdrawal) on separate lines, update `balance` after each, and print the final balance.",
        "50\n-30\n20",
        "140",
        "balance = 100\n# Read 3 transactions and update balance\n",
        [
            {"input": "50\n-30\n20\n", "expected_output": "140"},
            {"input": "-100\n25\n-5\n", "expected_output": "20"},
        ],
        [
            "You can update a variable using its current value: `balance = balance + amount`.",
            "Concept: Augmented assignment `balance += int(input())` adds to the existing variable.",
            "Read three integers with `int(input())`, add each to `balance` using `+=`, and `print(balance)`.",
        ],
        "balance = 100\nbalance += int(input())\nbalance += int(input())\nbalance += int(input())\nprint(balance)\n",
    ),

    # ==================== DATA TYPES (4) ====================
    _q(
        5,
        "String to Integer Sum",
        "Data types",
        "Beginner",
        "Read two numeric strings from separate lines, convert them to integers, and print their sum.",
        "14\n26",
        "40",
        "s1 = input()\ns2 = input()\n# Convert to int and print sum\n",
        [
            {"input": "14\n26\n", "expected_output": "40"},
            {"input": "0\n99\n", "expected_output": "99"},
        ],
        [
            "`input()` always returns a string (`str`), even when the user types digits.",
            "Concept: Type casting with `int(text)` converts a numeric string into an integer so `+` performs addition instead of joining text.",
            "Convert both inputs using `int(s1)` and `int(s2)` and print their sum.",
        ],
        "s1 = input()\ns2 = input()\nprint(int(s1) + int(s2))\n",
    ),
    _q(
        6,
        "Average as Float",
        "Data types",
        "Beginner",
        "Read three integers (one per line) and print their exact average rounded to 1 decimal place.",
        "4\n5\n8",
        "5.7",
        "a = int(input())\nb = int(input())\nc = int(input())\n# Print average to 1 decimal place\n",
        [
            {"input": "4\n5\n8\n", "expected_output": "5.7"},
            {"input": "10\n20\n30\n", "expected_output": "20.0"},
        ],
        [
            "Use `/` for floating-point division, not `//`.",
            "Concept: Dividing integers with `/` produces a `float`. Use `f'{avg:.1f}'` to format to 1 decimal place.",
            "Calculate `avg = (a + b + c) / 3` and `print(f'{avg:.1f}')`.",
        ],
        "a = int(input())\nb = int(input())\nc = int(input())\navg = (a + b + c) / 3\nprint(f'{avg:.1f}')\n",
    ),
    _q(
        7,
        "Boolean Truthiness Check",
        "Data types",
        "Intermediate",
        "Read a line of text. Print `True` if the stripped text is non-empty, or `False` if it is empty.",
        "hello",
        "True",
        "text = input().strip()\n# Print True or False based on whether text is non-empty\n",
        [
            {"input": "hello\n", "expected_output": "True"},
            {"input": "   \n", "expected_output": "False"},
        ],
        [
            "Python can convert any value to a `bool` using `bool(value)`.",
            "Concept: Empty strings `''` are falsy (`False`), while any non-empty string is truthy (`True`).",
            "Simply call `print(bool(text))` after stripping whitespace.",
        ],
        "text = input().strip()\nprint(bool(text))\n",
    ),
    _q(
        8,
        "Mixed Type Sentence",
        "Data types",
        "Intermediate",
        "Read an item name (str), quantity (int), and unit price (float) on separate lines. Print `<quantity> x <item> = <total>` with total to 2 decimal places.",
        "Notebook\n3\n4.5",
        "3 x Notebook = 13.50",
        "item = input().strip()\nqty = int(input())\nprice = float(input())\n# Print formatted summary\n",
        [
            {"input": "Notebook\n3\n4.5\n", "expected_output": "3 x Notebook = 13.50"},
            {"input": "Pen\n5\n1.2\n", "expected_output": "5 x Pen = 6.00"},
        ],
        [
            "Multiply the integer quantity by the float price to get the total.",
            "Concept: Mixing `int` and `float` in multiplication automatically yields a `float`. F-strings handle converting numbers to text.",
            "Compute `total = qty * price` and `print(f'{qty} x {item} = {total:.2f}')`.",
        ],
        "item = input().strip()\nqty = int(input())\nprice = float(input())\ntotal = qty * price\nprint(f'{qty} x {item} = {total:.2f}')\n",
    ),

    # ==================== OPERATORS (4) ====================
    _q(
        9,
        "Quotient and Remainder",
        "Operators",
        "Beginner",
        "Read two integers `a` and `b` (with `b > 0`). Print the integer quotient and remainder separated by a space.",
        "17\n5",
        "3 2",
        "a = int(input())\nb = int(input())\n# Print floor quotient and remainder\n",
        [
            {"input": "17\n5\n", "expected_output": "3 2"},
            {"input": "20\n4\n", "expected_output": "5 0"},
        ],
        [
            "Python has separate operators for floor division and modulo (remainder).",
            "Concept: `//` gives the whole-number quotient, and `%` gives the remainder after division.",
            "Use `print(a // b, a % b)`.",
        ],
        "a = int(input())\nb = int(input())\nprint(a // b, a % b)\n",
    ),
    _q(
        10,
        "Seconds to Minutes and Seconds",
        "Operators",
        "Beginner",
        "Read a total number of seconds (integer) and print it as `<minutes>m <seconds>s`.",
        "135",
        "2m 15s",
        "total_seconds = int(input())\n# Convert to minutes and remaining seconds\n",
        [
            {"input": "135\n", "expected_output": "2m 15s"},
            {"input": "60\n", "expected_output": "1m 0s"},
        ],
        [
            "There are 60 seconds in 1 minute. How many full 60s fit into `total_seconds`?",
            "Concept: `total_seconds // 60` gives minutes, and `total_seconds % 60` gives the leftover seconds.",
            "Compute `minutes = total_seconds // 60` and `seconds = total_seconds % 60`, then print `f'{minutes}m {seconds}s'`.",
        ],
        "total_seconds = int(input())\nminutes = total_seconds // 60\nseconds = total_seconds % 60\nprint(f'{minutes}m {seconds}s')\n",
    ),
    _q(
        11,
        "Range Eligibility Check",
        "Operators",
        "Intermediate",
        "Read an integer `score`. Print `True` if `score` is between 50 and 100 inclusive, otherwise `False`.",
        "75",
        "True",
        "score = int(input())\n# Check if 50 <= score <= 100\n",
        [
            {"input": "75\n", "expected_output": "True"},
            {"input": "49\n", "expected_output": "False"},
            {"input": "100\n", "expected_output": "True"},
        ],
        [
            "You need two conditions to both be true: at least 50 AND at most 100.",
            "Concept: Logical `and` requires both comparisons to be True. Python also supports chained comparisons like `50 <= score <= 100`.",
            "Write `print(50 <= score <= 100)`.",
        ],
        "score = int(input())\nprint(50 <= score <= 100)\n",
    ),
    _q(
        12,
        "Compound Power Difference",
        "Operators",
        "Advanced",
        "Read two integers `x` and `n`. Print `x**n - (x * n)`.",
        "3\n4",
        "69",
        "x = int(input())\nn = int(input())\n# Compute x to the power n minus x times n\n",
        [
            {"input": "3\n4\n", "expected_output": "69"},
            {"input": "2\n5\n", "expected_output": "22"},
        ],
        [
            "Use `**` for exponentiation in Python (not `^`).",
            "Concept: `**` has higher precedence than `*`, which has higher precedence than `-`.",
            "Compute `print(x ** n - (x * n))`.",
        ],
        "x = int(input())\nn = int(input())\nprint(x ** n - (x * n))\n",
    ),

    # ==================== IF-ELSE (4) ====================
    _q(
        13,
        "Even or Odd",
        "If-else",
        "Beginner",
        "Read an integer `n`. Print `Even` if it is divisible by 2, otherwise print `Odd`.",
        "18",
        "Even",
        "n = int(input())\n# Check if n is even or odd\n",
        [
            {"input": "18\n", "expected_output": "Even"},
            {"input": "7\n", "expected_output": "Odd"},
            {"input": "0\n", "expected_output": "Even"},
        ],
        [
            "A number is even when dividing by 2 leaves a remainder of 0.",
            "Concept: Combine `%` with `==` inside an `if` statement: `if n % 2 == 0:`.",
            "Use `if n % 2 == 0: print('Even')` and `else: print('Odd')`.",
        ],
        "n = int(input())\nif n % 2 == 0:\n    print('Even')\nelse:\n    print('Odd')\n",
    ),
    _q(
        14,
        "Grade Classifier",
        "If-else",
        "Beginner",
        "Read an integer score (0-100). Print `A` for >=90, `B` for >=80, `C` for >=70, `D` for >=60, and `F` otherwise.",
        "84",
        "B",
        "score = int(input())\n# Print letter grade\n",
        [
            {"input": "84\n", "expected_output": "B"},
            {"input": "95\n", "expected_output": "A"},
            {"input": "52\n", "expected_output": "F"},
        ],
        [
            "Check the highest grade threshold first and work downward.",
            "Concept: `if / elif / else` runs only the first matching branch.",
            "Check `score >= 90`, then `elif score >= 80`, `elif score >= 70`, `elif score >= 60`, and `else: print('F')`.",
        ],
        "score = int(input())\nif score >= 90:\n    print('A')\nelif score >= 80:\n    print('B')\nelif score >= 70:\n    print('C')\nelif score >= 60:\n    print('D')\nelse:\n    print('F')\n",
    ),
    _q(
        15,
        "Leap Year Checker",
        "If-else",
        "Intermediate",
        "Read a year (integer). Print `Leap` if it is a leap year, otherwise `Common`. (Divisible by 400 -> Leap; divisible by 100 -> Common; divisible by 4 -> Leap; else Common).",
        "2024",
        "Leap",
        "year = int(input())\n# Determine if year is Leap or Common\n",
        [
            {"input": "2024\n", "expected_output": "Leap"},
            {"input": "1900\n", "expected_output": "Common"},
            {"input": "2000\n", "expected_output": "Leap"},
        ],
        [
            "Handle the 400 and 100 rules before checking divisibility by 4.",
            "Concept: Order matters in `elif` chains when one condition is more specific than another.",
            "Check `year % 400 == 0` -> Leap, `elif year % 100 == 0` -> Common, `elif year % 4 == 0` -> Leap, `else` -> Common.",
        ],
        "year = int(input())\nif year % 400 == 0:\n    print('Leap')\nelif year % 100 == 0:\n    print('Common')\nelif year % 4 == 0:\n    print('Leap')\nelse:\n    print('Common')\n",
    ),
    _q(
        16,
        "Triangle Type",
        "If-else",
        "Advanced",
        "Read three positive integers representing triangle side lengths on separate lines. Print `Equilateral` if all 3 are equal, `Isosceles` if exactly 2 are equal, or `Scalene` if all 3 are different.",
        "5\n5\n8",
        "Isosceles",
        "a = int(input())\nb = int(input())\nc = int(input())\n# Classify the triangle\n",
        [
            {"input": "5\n5\n8\n", "expected_output": "Isosceles"},
            {"input": "4\n4\n4\n", "expected_output": "Equilateral"},
            {"input": "3\n4\n5\n", "expected_output": "Scalene"},
        ],
        [
            "Check for `Equilateral` (`a == b == c`) first.",
            "Concept: If all three are not equal, check if any pair is equal (`a == b or b == c or a == c`).",
            "Use `if a == b == c: print('Equilateral')`, `elif a == b or b == c or a == c: print('Isosceles')`, `else: print('Scalene')`.",
        ],
        "a = int(input())\nb = int(input())\nc = int(input())\nif a == b == c:\n    print('Equilateral')\nelif a == b or b == c or a == c:\n    print('Isosceles')\nelse:\n    print('Scalene')\n",
    ),

    # ==================== LOOPS (5) ====================
    _q(
        17,
        "Sum from 1 to N",
        "Loops",
        "Beginner",
        "Read a positive integer `n` and print the sum of all integers from 1 to `n` inclusive using a loop.",
        "5",
        "15",
        "n = int(input())\ntotal = 0\n# Loop from 1 to n\n",
        [
            {"input": "5\n", "expected_output": "15"},
            {"input": "10\n", "expected_output": "55"},
        ],
        [
            "Remember that `range(1, n)` stops at `n - 1`.",
            "Concept: `range(1, n + 1)` includes `n`. Accumulate into `total` inside the loop.",
            "Write `for i in range(1, n + 1): total += i` and then `print(total)`.",
        ],
        "n = int(input())\ntotal = 0\nfor i in range(1, n + 1):\n    total += i\nprint(total)\n",
    ),
    _q(
        18,
        "Countdown Printer",
        "Loops",
        "Beginner",
        "Read a positive integer `n` and print numbers from `n` down to 1 on separate lines.",
        "3",
        "3\n2\n1",
        "n = int(input())\n# Print countdown from n to 1\n",
        [
            {"input": "3\n", "expected_output": "3\n2\n1"},
            {"input": "1\n", "expected_output": "1"},
        ],
        [
            "To count backward with `range()`, you need a negative step.",
            "Concept: `range(start, stop, step)` stops before `stop`, so to include `1`, `stop` should be `0`.",
            "Use `for i in range(n, 0, -1): print(i)`.",
        ],
        "n = int(input())\nfor i in range(n, 0, -1):\n    print(i)\n",
    ),
    _q(
        19,
        "Factorial Calculator",
        "Loops",
        "Intermediate",
        "Read a non-negative integer `n` and print `n!` (the factorial of `n`). Note: `0! = 1`.",
        "5",
        "120",
        "n = int(input())\nresult = 1\n# Multiply numbers from 1 to n\n",
        [
            {"input": "5\n", "expected_output": "120"},
            {"input": "0\n", "expected_output": "1"},
        ],
        [
            "Start your accumulator `result` at `1` (not `0`, because multiplying by 0 gives 0).",
            "Concept: Loop `for i in range(1, n + 1):` and multiply `result *= i`. When `n == 0`, the loop runs 0 times and `result` stays `1`.",
            "Write `for i in range(1, n + 1): result *= i` and `print(result)`.",
        ],
        "n = int(input())\nresult = 1\nfor i in range(1, n + 1):\n    result *= i\nprint(result)\n",
    ),
    _q(
        20,
        "Count Multiples of 3",
        "Loops",
        "Intermediate",
        "Read an integer `n` (`n >= 1`). Count how many integers from 1 to `n` inclusive are divisible by 3 and print the count.",
        "10",
        "3",
        "n = int(input())\ncount = 0\n# Count multiples of 3\n",
        [
            {"input": "10\n", "expected_output": "3"},
            {"input": "9\n", "expected_output": "3"},
            {"input": "2\n", "expected_output": "0"},
        ],
        [
            "Check divisibility inside the loop using `i % 3 == 0`.",
            "Concept: Combining a `for` loop with an `if` condition lets you filter and count matching items.",
            "Loop `for i in range(1, n + 1):`, if `i % 3 == 0: count += 1`, then `print(count)`.",
        ],
        "n = int(input())\ncount = 0\nfor i in range(1, n + 1):\n    if i % 3 == 0:\n        count += 1\nprint(count)\n",
    ),
    _q(
        21,
        "Prime Number Check",
        "Loops",
        "Advanced",
        "Read an integer `n` (`n >= 1`). Print `Prime` if it has exactly two divisors (1 and itself), otherwise `Not Prime`.",
        "13",
        "Prime",
        "n = int(input())\n# Check if n is prime\n",
        [
            {"input": "13\n", "expected_output": "Prime"},
            {"input": "1\n", "expected_output": "Not Prime"},
            {"input": "12\n", "expected_output": "Not Prime"},
        ],
        [
            "Numbers less than 2 (like 1) are not prime.",
            "Concept: Test potential divisors from `2` up to `n - 1` (or `int(n ** 0.5) + 1`). If any divides `n` evenly, `n` is not prime.",
            "If `n < 2`, print `'Not Prime'`. Otherwise loop `d` from `2` to `int(n ** 0.5) + 1`; if `n % d == 0`, set `is_prime = False` and `break`.",
        ],
        "n = int(input())\nif n < 2:\n    print('Not Prime')\nelse:\n    is_prime = True\n    for d in range(2, int(n ** 0.5) + 1):\n        if n % d == 0:\n            is_prime = False\n            break\n    print('Prime' if is_prime else 'Not Prime')\n",
    ),

    # ==================== STRINGS (4) ====================
    _q(
        22,
        "Reverse a String",
        "Strings",
        "Beginner",
        "Read a string and print it reversed.",
        "Python",
        "nohtyP",
        "text = input()\n# Print the reversed string\n",
        [
            {"input": "Python\n", "expected_output": "nohtyP"},
            {"input": "abc123\n", "expected_output": "321cba"},
        ],
        [
            "Python string slicing supports a step value: `text[start:stop:step]`.",
            "Concept: A step of `-1` walks through a string from end to start.",
            "Use `print(text[::-1])`.",
        ],
        "text = input()\nprint(text[::-1])\n",
    ),
    _q(
        23,
        "Vowel Counter",
        "Strings",
        "Beginner",
        "Read a sentence and print the total number of vowels (`a, e, i, o, u`, case-insensitive).",
        "Hello World",
        "3",
        "text = input()\n# Count vowels in text\n",
        [
            {"input": "Hello World\n", "expected_output": "3"},
            {"input": "AEIOU\n", "expected_output": "5"},
        ],
        [
            "Convert the string to lowercase first so you only check `'aeiou'`.",
            "Concept: You can iterate over characters in a string with `for ch in text.lower():` and check `if ch in 'aeiou':`.",
            "Initialize `count = 0`, loop through `text.lower()`, increment `count` when `ch in 'aeiou'`, and print `count`.",
        ],
        "text = input()\ncount = 0\nfor ch in text.lower():\n    if ch in 'aeiou':\n        count += 1\nprint(count)\n",
    ),
    _q(
        24,
        "Palindrome Detector",
        "Strings",
        "Intermediate",
        "Read a word. Print `Yes` if it reads the same forwards and backwards (ignoring case), otherwise `No`.",
        "Level",
        "Yes",
        "word = input().strip()\n# Check if word is a palindrome\n",
        [
            {"input": "Level\n", "expected_output": "Yes"},
            {"input": "Code\n", "expected_output": "No"},
        ],
        [
            "Normalize case with `.lower()` before comparing.",
            "Concept: A string is a palindrome if `normalized == normalized[::-1]`.",
            "Set `w = word.lower()` and print `'Yes'` if `w == w[::-1]` else `'No'`.",
        ],
        "word = input().strip().lower()\nprint('Yes' if word == word[::-1] else 'No')\n",
    ),
    _q(
        25,
        "Title Case Words",
        "Strings",
        "Advanced",
        "Read a sentence with extra spaces, split it into words, capitalize the first letter of each word (lowercase the rest), and print them joined by single spaces.",
        "  hello   WORLD  python ",
        "Hello World Python",
        "sentence = input()\n# Clean spaces and format each word\n",
        [
            {"input": "  hello   WORLD  python \n", "expected_output": "Hello World Python"},
            {"input": "code mentor\n", "expected_output": "Code Mentor"},
        ],
        [
            "Calling `.split()` with no arguments automatically removes extra whitespace.",
            "Concept: `[w.capitalize() for w in sentence.split()]` formats each word, and `' '.join(...)` joins them.",
            "Use `words = [w.capitalize() for w in sentence.split()]` and `print(' '.join(words))`.",
        ],
        "sentence = input()\nwords = [w.capitalize() for w in sentence.split()]\nprint(' '.join(words))\n",
    ),

    # ==================== LISTS (5) ====================
    _q(
        26,
        "Sum of List Numbers",
        "Lists",
        "Beginner",
        "Read space-separated integers on one line into a list and print their sum.",
        "3 7 2 8",
        "20",
        "nums = [int(x) for x in input().split()]\n# Print the sum of nums\n",
        [
            {"input": "3 7 2 8\n", "expected_output": "20"},
            {"input": "-5 10 5\n", "expected_output": "10"},
        ],
        [
            "Python has a built-in function that adds all numbers in a list.",
            "Concept: `sum(nums)` returns the total of a list of numbers (or you can accumulate in a `for` loop).",
            "Call `print(sum(nums))`.",
        ],
        "nums = [int(x) for x in input().split()]\nprint(sum(nums))\n",
    ),
    _q(
        27,
        "Find Maximum Without max()",
        "Lists",
        "Beginner",
        "Read space-separated integers on one line and print the largest number using a loop.",
        "4 19 2 11",
        "19",
        "nums = [int(x) for x in input().split()]\n# Find and print the largest value\n",
        [
            {"input": "4 19 2 11\n", "expected_output": "19"},
            {"input": "-10 -3 -25\n", "expected_output": "-3"},
        ],
        [
            "Start by assuming the first element `nums[0]` is the largest (not `0`, in case numbers are negative!).",
            "Concept: Loop over `nums`; whenever `n > largest`, update `largest = n`.",
            "Set `largest = nums[0]`, loop `for n in nums:`, update `if n > largest: largest = n`, then `print(largest)`.",
        ],
        "nums = [int(x) for x in input().split()]\nlargest = nums[0]\nfor n in nums:\n    if n > largest:\n        largest = n\nprint(largest)\n",
    ),
    _q(
        28,
        "Filter Positive Numbers",
        "Lists",
        "Intermediate",
        "Read space-separated integers. Build a new list containing only the positive numbers (`> 0`) in the same order and print them space-separated (or `None` if empty).",
        "-2 5 0 9 -1 3",
        "5 9 3",
        "nums = [int(x) for x in input().split()]\n# Filter positive numbers\n",
        [
            {"input": "-2 5 0 9 -1 3\n", "expected_output": "5 9 3"},
            {"input": "-4 0 -1\n", "expected_output": "None"},
        ],
        [
            "Create an empty list `positives = []` and `.append()` numbers that are `> 0`.",
            "Concept: Remember `positives.append(n)` modifies the list in place—do not write `positives = positives.append(n)`!",
            "Collect `positives = [n for n in nums if n > 0]`. If `positives` is non-empty, print `' '.join(map(str, positives))`, else print `'None'`.",
        ],
        "nums = [int(x) for x in input().split()]\npositives = [n for n in nums if n > 0]\nif positives:\n    print(' '.join(map(str, positives)))\nelse:\n    print('None')\n",
    ),
    _q(
        29,
        "Remove Duplicates Preserving Order",
        "Lists",
        "Intermediate",
        "Read space-separated integers and print the unique integers in their original order, separated by spaces.",
        "4 2 4 7 2 9",
        "4 2 7 9",
        "nums = [int(x) for x in input().split()]\nunique = []\n# Append each number only if not already in unique\n",
        [
            {"input": "4 2 4 7 2 9\n", "expected_output": "4 2 7 9"},
            {"input": "1 1 1\n", "expected_output": "1"},
        ],
        [
            "`set()` removes duplicates, but it does not guarantee original order.",
            "Concept: Keep a `unique = []` list and check `if n not in unique:` before appending.",
            "Loop `for n in nums:`: if `n not in unique: unique.append(n)`, then `print(' '.join(map(str, unique)))`.",
        ],
        "nums = [int(x) for x in input().split()]\nunique = []\nfor n in nums:\n    if n not in unique:\n        unique.append(n)\nprint(' '.join(map(str, unique)))\n",
    ),
    _q(
        30,
        "Second Largest Element",
        "Lists",
        "Advanced",
        "Read space-separated integers (at least 2 distinct values). Print the second largest distinct integer.",
        "10 20 20 5 8",
        "10",
        "nums = [int(x) for x in input().split()]\n# Find second largest distinct integer\n",
        [
            {"input": "10 20 20 5 8\n", "expected_output": "10"},
            {"input": "-1 -5 -2 -1\n", "expected_output": "-2"},
        ],
        [
            "If you remove duplicates first, sorting makes finding the second largest easy.",
            "Concept: `sorted(set(nums))` gives unique values in ascending order; index `[-2]` is the second largest.",
            "Write `unique_sorted = sorted(set(nums))` and `print(unique_sorted[-2])`.",
        ],
        "nums = [int(x) for x in input().split()]\nunique_sorted = sorted(set(nums))\nprint(unique_sorted[-2])\n",
    ),

    # ==================== TUPLES (4) ====================
    _q(
        31,
        "Tuple Unpacking Coordinates",
        "Tuples",
        "Beginner",
        "Read two integers `x` and `y` on separate lines, store them in a tuple `point = (x, y)`, unpack them into `px, py`, and print `X=<px>, Y=<py>`.",
        "4\n9",
        "X=4, Y=9",
        "x = int(input())\ny = int(input())\npoint = (x, y)\n# Unpack point and print\n",
        [
            {"input": "4\n9\n", "expected_output": "X=4, Y=9"},
            {"input": "-2\n0\n", "expected_output": "X=-2, Y=0"},
        ],
        [
            "Tuple unpacking assigns multiple variables in one line.",
            "Concept: `px, py = point` extracts the first and second items of the tuple.",
            "Write `px, py = point` and `print(f'X={px}, Y={py}')`.",
        ],
        "x = int(input())\ny = int(input())\npoint = (x, y)\npx, py = point\nprint(f'X={px}, Y={py}')\n",
    ),
    _q(
        32,
        "Min and Max Tuple",
        "Tuples",
        "Beginner",
        "Read space-separated integers, create a tuple `(min_val, max_val)`, and print `Min: <min_val>, Max: <max_val>`.",
        "8 3 15 6",
        "Min: 3, Max: 15",
        "nums = tuple(int(x) for x in input().split())\n# Build (min_val, max_val) and print\n",
        [
            {"input": "8 3 15 6\n", "expected_output": "Min: 3, Max: 15"},
            {"input": "5\n", "expected_output": "Min: 5, Max: 5"},
        ],
        [
            "`min()` and `max()` work on tuples just like lists.",
            "Concept: Tuples are immutable sequences, ideal for returning or grouping fixed pairs like `(min(nums), max(nums))`.",
            "Set `bounds = (min(nums), max(nums))` and `print(f'Min: {bounds[0]}, Max: {bounds[1]}')`.",
        ],
        "nums = tuple(int(x) for x in input().split())\nbounds = (min(nums), max(nums))\nprint(f'Min: {bounds[0]}, Max: {bounds[1]}')\n",
    ),
    _q(
        33,
        "Count Occurrences in Tuple",
        "Tuples",
        "Intermediate",
        "Read space-separated words on line 1 into a tuple, and a target word on line 2. Print how many times the target appears in the tuple.",
        "red blue red green red\nred",
        "3",
        "items = tuple(input().split())\ntarget = input().strip()\n# Print occurrence count\n",
        [
            {"input": "red blue red green red\nred\n", "expected_output": "3"},
            {"input": "cat dog\nbird\n", "expected_output": "0"},
        ],
        [
            "Tuples have a built-in `.count(value)` method.",
            "Concept: Even though tuples cannot be modified, you can still query them with `.count()` and `.index()`.",
            "Call `print(items.count(target))`.",
        ],
        "items = tuple(input().split())\ntarget = input().strip()\nprint(items.count(target))\n",
    ),
    _q(
        34,
        "Sort List of Tuple Pairs",
        "Tuples",
        "Advanced",
        "Read `n` lines of `<name> <score>` pairs (first line is `n`). Store them as `(name, score)` tuples, sort by score descending, and print each `<name>: <score>`.",
        "3\nAna 85\nBen 92\nCara 78",
        "Ben: 92\nAna: 85\nCara: 78",
        "n = int(input())\npairs = []\nfor _ in range(n):\n    name, score = input().split()\n    pairs.append((name, int(score)))\n# Sort pairs by score descending and print\n",
        [
            {"input": "3\nAna 85\nBen 92\nCara 78\n", "expected_output": "Ben: 92\nAna: 85\nCara: 78"},
            {"input": "2\nZoe 50\nMax 90\n", "expected_output": "Max: 90\nZoe: 50"},
        ],
        [
            "Use `sorted(pairs, key=..., reverse=True)` to sort by the second tuple element.",
            "Concept: `lambda item: item[1]` tells `sorted()` to look at the score (`index 1`) of each tuple.",
            "Sort with `pairs.sort(key=lambda p: p[1], reverse=True)` and loop to print `f'{name}: {score}'`.",
        ],
        "n = int(input())\npairs = []\nfor _ in range(n):\n    name, score = input().split()\n    pairs.append((name, int(score)))\npairs.sort(key=lambda p: p[1], reverse=True)\nfor name, score in pairs:\n    print(f'{name}: {score}')\n",
    ),

    # ==================== DICTIONARIES (4) ====================
    _q(
        35,
        "Student Score Lookup",
        "Dictionaries",
        "Beginner",
        "Given `scores = {'Alice': 90, 'Bob': 78, 'Cara': 85}`, read a student name from input and print their score, or `Not Found` if missing.",
        "Bob",
        "78",
        "scores = {'Alice': 90, 'Bob': 78, 'Cara': 85}\nname = input().strip()\n# Print score or 'Not Found'\n",
        [
            {"input": "Bob\n", "expected_output": "78"},
            {"input": "Dan\n", "expected_output": "Not Found"},
        ],
        [
            "Using `scores[name]` directly crashes with `KeyError` if the name is missing.",
            "Concept: `dict.get(key, default)` safely returns `default` when the key does not exist.",
            "Use `print(scores.get(name, 'Not Found'))`.",
        ],
        "scores = {'Alice': 90, 'Bob': 78, 'Cara': 85}\nname = input().strip()\nprint(scores.get(name, 'Not Found'))\n",
    ),
    _q(
        36,
        "Character Frequency Counter",
        "Dictionaries",
        "Intermediate",
        "Read a lowercase word. Build a dictionary of character counts and print each unique character in sorted order as `<char>:<count>` on separate lines.",
        "banana",
        "a:3\nb:1\nn:2",
        "word = input().strip()\ncounts = {}\n# Count characters and print sorted by key\n",
        [
            {"input": "banana\n", "expected_output": "a:3\nb:1\nn:2"},
            {"input": "code\n", "expected_output": "c:1\nd:1\ne:1\no:1"},
        ],
        [
            "Update each character's count using `counts[ch] = counts.get(ch, 0) + 1`.",
            "Concept: `sorted(counts.keys())` lets you iterate over dictionary keys in alphabetical order.",
            "Loop `for ch in word: counts[ch] = counts.get(ch, 0) + 1`, then `for ch in sorted(counts): print(f'{ch}:{counts[ch]}')`.",
        ],
        "word = input().strip()\ncounts = {}\nfor ch in word:\n    counts[ch] = counts.get(ch, 0) + 1\nfor ch in sorted(counts):\n    print(f'{ch}:{counts[ch]}')\n",
    ),
    _q(
        37,
        "Merge Two Inventory Dictionaries",
        "Dictionaries",
        "Intermediate",
        "Read `n` lines of `<item> <qty>` for store A, then `m` lines for store B. Combine quantities for matching items and print sorted `<item> <total>` lines.",
        "2\napple 3\nbanana 2\n2\napple 4\norange 5",
        "apple 7\nbanana 2\norange 5",
        "inv = {}\nfor _ in range(2):\n    n = int(input())\n    for _ in range(n):\n        item, qty = input().split()\n        # Add qty to inv[item]\n",
        [
            {"input": "2\napple 3\nbanana 2\n2\napple 4\norange 5\n", "expected_output": "apple 7\nbanana 2\norange 5"},
            {"input": "1\npen 5\n1\npen 5\n", "expected_output": "pen 10"},
        ],
        [
            "You can add directly into a single dictionary using `.get(item, 0)`.",
            "Concept: `inv[item] = inv.get(item, 0) + int(qty)` handles both new and existing keys.",
            "Accumulate into `inv`, then loop `for item in sorted(inv): print(item, inv[item])`.",
        ],
        "inv = {}\nfor _ in range(2):\n    n = int(input())\n    for _ in range(n):\n        item, qty = input().split()\n        inv[item] = inv.get(item, 0) + int(qty)\nfor item in sorted(inv):\n    print(item, inv[item])\n",
    ),
    _q(
        38,
        "Top Scoring Student",
        "Dictionaries",
        "Advanced",
        "Read `n` lines of `<name> <score>`. Store them in a dictionary and print the name of the student with the highest score.",
        "3\nLiam 76\nMaya 94\nNoah 88",
        "Maya",
        "n = int(input())\ngrades = {}\nfor _ in range(n):\n    name, score = input().split()\n    grades[name] = int(score)\n# Print name with highest score\n",
        [
            {"input": "3\nLiam 76\nMaya 94\nNoah 88\n", "expected_output": "Maya"},
            {"input": "2\nAva 60\nLeo 60\n", "expected_output": "Ava"},
        ],
        [
            "You can track `best_name` and `best_score` while looping over `grades.items()`.",
            "Concept: `max(grades, key=grades.get)` also finds the key whose value is largest.",
            "Use `print(max(grades, key=grades.get))`.",
        ],
        "n = int(input())\ngrades = {}\nfor _ in range(n):\n    name, score = input().split()\n    grades[name] = int(score)\nprint(max(grades, key=grades.get))\n",
    ),

    # ==================== FUNCTIONS (4) ====================
    _q(
        39,
        "Square Function",
        "Functions",
        "Beginner",
        "Define a function `square(n)` that returns `n * n`. Read an integer `x`, call `square(x)`, and print the returned value.",
        "6",
        "36",
        "def square(n):\n    # Return the square of n\n    pass\n\nx = int(input())\nprint(square(x))\n",
        [
            {"input": "6\n", "expected_output": "36"},
            {"input": "-4\n", "expected_output": "16"},
        ],
        [
            "Replace `pass` with a `return` statement.",
            "Concept: `return` sends a value back from the function to the caller; `print()` only displays it on screen.",
            "Inside `square(n)`, write `return n * n`.",
        ],
        "def square(n):\n    return n * n\n\nx = int(input())\nprint(square(x))\n",
    ),
    _q(
        40,
        "Is Even Helper Function",
        "Functions",
        "Beginner",
        "Write a function `is_even(n)` that returns `True` if `n` is even and `False` otherwise. Read an integer and print `is_even(num)`.",
        "12",
        "True",
        "def is_even(n):\n    # Return True or False\n    pass\n\nnum = int(input())\nprint(is_even(num))\n",
        [
            {"input": "12\n", "expected_output": "True"},
            {"input": "9\n", "expected_output": "False"},
        ],
        [
            "The expression `n % 2 == 0` already evaluates to a boolean (`True` or `False`).",
            "Concept: Boolean functions can directly return the result of a comparison.",
            "Inside `is_even(n)`, write `return n % 2 == 0`.",
        ],
        "def is_even(n):\n    return n % 2 == 0\n\nnum = int(input())\nprint(is_even(num))\n",
    ),
    _q(
        41,
        "Celsius to Fahrenheit Function",
        "Functions",
        "Intermediate",
        "Write a function `c_to_f(c)` that returns `(c * 9 / 5) + 32`. Read a float `c` and print the result formatted to 1 decimal place.",
        "25",
        "77.0",
        "def c_to_f(c):\n    # Convert Celsius to Fahrenheit\n    pass\n\nc = float(input())\nprint(f'{c_to_f(c):.1f}')\n",
        [
            {"input": "25\n", "expected_output": "77.0"},
            {"input": "0\n", "expected_output": "32.0"},
        ],
        [
            "Return the converted value from `c_to_f` instead of printing inside it.",
            "Concept: Separating calculation (`return`) from display (`print`) makes functions reusable.",
            "Inside `c_to_f(c)`, write `return (c * 9 / 5) + 32`.",
        ],
        "def c_to_f(c):\n    return (c * 9 / 5) + 32\n\nc = float(input())\nprint(f'{c_to_f(c):.1f}')\n",
    ),
    _q(
        42,
        "Recursive Sum of Digits",
        "Functions",
        "Advanced",
        "Write a function `sum_digits(n)` that returns the sum of digits of a non-negative integer `n`. Read `n` and print `sum_digits(n)`.",
        "472",
        "13",
        "def sum_digits(n):\n    # Return the sum of digits of n\n    pass\n\nn = int(input())\nprint(sum_digits(n))\n",
        [
            {"input": "472\n", "expected_output": "13"},
            {"input": "0\n", "expected_output": "0"},
            {"input": "999\n", "expected_output": "27"},
        ],
        [
            "You can get the last digit with `n % 10` and the remaining digits with `n // 10`.",
            "Concept: A recursive function solves a base case (`n < 10 -> return n`) and reduces larger cases (`n % 10 + sum_digits(n // 10)`).",
            "Write `if n < 10: return n` and `return (n % 10) + sum_digits(n // 10)`.",
        ],
        "def sum_digits(n):\n    if n < 10:\n        return n\n    return (n % 10) + sum_digits(n // 10)\n\nn = int(input())\nprint(sum_digits(n))\n",
    ),
    # ==================== LEETCODE-STYLE MULTI-DIFFICULTY CHALLENGES (6) ====================
    _q(
        43,
        "Two Sum Indices",
        "Lists",
        "Beginner",
        "Read space-separated integers on line 1 and a target integer on line 2. Print the two 0-based indices `i j` (with `i < j`) whose values add up to `target`.",
        "2 7 11 15\n9",
        "0 1",
        "# Read nums and target, then print the two 0-based indices\n",
        [
            {"input": "2 7 11 15\n9\n", "expected_output": "0 1"},
            {"input": "3 2 4\n6\n", "expected_output": "1 2"},
        ],
        [
            "Store previously seen numbers and their indices in a map/dictionary as you scan.",
            "For each number `x` at index `i`, check if `target - x` was already seen.",
            "If `target - x` is in `seen`, print `seen[target - x]` and `i` separated by a space.",
        ],
        "nums = list(map(int, input().split()))\ntarget = int(input())\nseen = {}\nfor i, x in enumerate(nums):\n    if target - x in seen:\n        print(seen[target - x], i)\n        break\n    seen[x] = i\n",
    ),
    _q(
        44,
        "Binary Search",
        "Lists",
        "Intermediate",
        "Read a sorted list of space-separated integers on line 1 and a target integer on line 2. Print the 0-based index of `target`, or `-1` if not found.",
        "-1 0 3 5 9 12\n9",
        "4",
        "# Implement binary search and print the index or -1\n",
        [
            {"input": "-1 0 3 5 9 12\n9\n", "expected_output": "4"},
            {"input": "-1 0 3 5 9 12\n2\n", "expected_output": "-1"},
        ],
        [
            "Maintain two pointers `lo = 0` and `hi = len(nums) - 1`.",
            "Check the middle element `mid = (lo + hi) // 2` and halve the search space each step.",
            "If `nums[mid] == target`, print `mid`; if `< target`, set `lo = mid + 1`; else `hi = mid - 1`.",
        ],
        "nums = list(map(int, input().split()))\ntarget = int(input())\nlo, hi = 0, len(nums) - 1\nans = -1\nwhile lo <= hi:\n    mid = (lo + hi) // 2\n    if nums[mid] == target:\n        ans = mid\n        break\n    elif nums[mid] < target:\n        lo = mid + 1\n    else:\n        hi = mid - 1\nprint(ans)\n",
    ),
    _q(
        45,
        "Valid Parentheses",
        "Strings",
        "Intermediate",
        "Read a string containing only `()`, `{}`, and `[]`. Print `True` if all brackets are closed in the correct order, otherwise `False`.",
        "()[]{}",
        "True",
        "# Use a stack to validate matching brackets\n",
        [
            {"input": "()[]{}\n", "expected_output": "True"},
            {"input": "([)]\n", "expected_output": "False"},
            {"input": "{[]}\n", "expected_output": "True"},
        ],
        [
            "Push opening brackets onto a stack (list) as you scan left to right.",
            "When you see a closing bracket, check if the stack is non-empty and its top matches.",
            "At the end, print `True` only if the stack is completely empty.",
        ],
        "s = input().strip()\npairs = {')': '(', ']': '[', '}': '{'}\nstack = []\nok = True\nfor ch in s:\n    if ch in '([{':\n        stack.append(ch)\n    elif not stack or stack.pop() != pairs.get(ch):\n        ok = False\n        break\nprint('True' if ok and not stack else 'False')\n",
    ),
    _q(
        46,
        "Maximum Subarray Sum",
        "Lists",
        "Intermediate",
        "Read space-separated integers on one line and print the maximum sum of any contiguous non-empty subarray (Kadane's algorithm).",
        "-2 1 -3 4 -1 2 1 -5 4",
        "6",
        "# Find the maximum contiguous subarray sum\n",
        [
            {"input": "-2 1 -3 4 -1 2 1 -5 4\n", "expected_output": "6"},
            {"input": "1\n", "expected_output": "1"},
            {"input": "-5 -2 -8\n", "expected_output": "-2"},
        ],
        [
            "Track both the best sum ending at the current position and the global best sum.",
            "At each element `x`, either extend the current subarray (`cur + x`) or start fresh at `x`.",
            "Update `cur = max(x, cur + x)` and `best = max(best, cur)`, then print `best`.",
        ],
        "nums = list(map(int, input().split()))\ncur = best = nums[0]\nfor x in nums[1:]:\n    cur = max(x, cur + x)\n    best = max(best, cur)\nprint(best)\n",
    ),
    _q(
        47,
        "Longest Common Prefix",
        "Strings",
        "Beginner",
        "Read space-separated words on one line and print their longest common prefix (or an empty line if none exists).",
        "flower flow flight",
        "fl",
        "# Find the longest common prefix among all words\n",
        [
            {"input": "flower flow flight\n", "expected_output": "fl"},
            {"input": "dog racecar car\n", "expected_output": ""},
        ],
        [
            "Start by assuming the first word is the prefix.",
            "Compare against each remaining word and shrink the prefix until it matches the start.",
            "Print the final prefix string.",
        ],
        "words = input().split()\nprefix = words[0] if words else ''\nfor w in words[1:]:\n    while not w.startswith(prefix):\n        prefix = prefix[:-1]\nprint(prefix)\n",
    ),
    _q(
        48,
        "Climbing Stairs",
        "Functions",
        "Advanced",
        "You are climbing a staircase of `n` steps. Each time you can climb 1 or 2 steps. Read `n` and print the number of distinct ways to reach the top.",
        "5",
        "8",
        "# Compute the number of distinct ways to climb n steps\n",
        [
            {"input": "2\n", "expected_output": "2"},
            {"input": "5\n", "expected_output": "8"},
            {"input": "10\n", "expected_output": "89"},
        ],
        [
            "To reach step `i`, you must come from step `i - 1` or step `i - 2`.",
            "This follows the Fibonacci sequence: `ways(1) = 1`, `ways(2) = 2`, `ways(i) = ways(i-1) + ways(i-2)`.",
            "Use two variables `a, b = 1, 1` and loop `n - 1` times updating `a, b = b, a + b`.",
        ],
        "n = int(input())\na, b = 1, 1\nfor _ in range(n - 1):\n    a, b = b, a + b\nprint(b if n > 0 else 0)\n",
    ),
]


def get_starter_code(question: dict[str, Any], language: str = "Python") -> str:
    """Return starter code template for the selected programming language."""
    if language == "Python":
        return str(question.get("starter_code", "# Write your solution here\n"))

    title = question.get("title", "Challenge")
    if language == "JavaScript":
        return (
            f"// {title} (JavaScript / Node.js)\n"
            "const fs = require('fs');\n"
            "const input = fs.readFileSync(0, 'utf8').trim().split(/\\r?\\n/);\n\n"
            "// Write your solution below and print with console.log()\n"
        )
    if language == "Java":
        return (
            f"// {title} (Java)\n"
            "import java.util.*;\n\n"
            "public class Main {\n"
            "    public static void main(String[] args) {\n"
            "        Scanner sc = new Scanner(System.in);\n"
            "        // Write your solution here\n"
            "    }\n"
            "}\n"
        )
    if language == "C":
        return (
            f"// {title} (C)\n"
            "#include <stdio.h>\n\n"
            "int main(void) {\n"
            "    // Read from stdin and print with printf()\n"
            "    return 0;\n"
            "}\n"
        )
    if language == "C++":
        return (
            f"// {title} (C++17)\n"
            "#include <iostream>\n"
            "#include <string>\n"
            "#include <vector>\n"
            "using namespace std;\n\n"
            "int main() {\n"
            "    // Read from cin and print with cout\n"
            "    return 0;\n"
            "}\n"
        )
    return str(question.get("starter_code", ""))


def get_all_questions() -> list[dict[str, Any]]:
    """Return the full list of original questions."""
    return QUESTIONS
