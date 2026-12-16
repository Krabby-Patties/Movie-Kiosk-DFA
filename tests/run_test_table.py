"""Run the 36 test strings in tests/cases.csv through the DFA and print the results table.

    python -m tests.run_test_table

Each string is run the same way as "python -m kiosk --run". The program
exits with 1 if any string gives a different verdict or final state than
the expected columns, which were written by hand from the design.
"""

import csv
import sys
from pathlib import Path

REPOSITORY_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPOSITORY_ROOT / "src"))

from kiosk.dfa import DFA, UnknownSymbolError  # noqa: E402

TEST_CASES_FILE = REPOSITORY_ROOT / "tests" / "cases.csv"


def run_one_test_case(automaton, input_text):
    """Return (verdict, final_state) for one input string; the verdict is accept, reject or error."""
    try:
        result = automaton.run(input_text)
    except UnknownSymbolError:
        return "error", ""
    verdict = "accept" if result.accepted else "reject"
    return verdict, result.final_state


def main():
    """Print the table of test strings and return 0 if every string passes."""
    automaton = DFA.load()
    with open(TEST_CASES_FILE, newline="", encoding="utf-8") as file:
        test_cases = list(csv.DictReader(file))

    header = f"{'#':>2}  {'input':<52} {'expected':<8} {'actual':<8} {'final state':<17} pass  what it tests"
    print(header)
    print("-" * len(header))
    passed_count = 0
    for test_case in test_cases:
        actual_verdict, actual_final_state = run_one_test_case(automaton, test_case["input"])
        passed = actual_verdict == test_case["expected"] and actual_final_state == test_case["expected_final"]
        if passed:
            passed_count += 1
        input_text = test_case["input"] or "(empty string)"
        print(f"{test_case['id']:>2}  {input_text:<52} {test_case['expected']:<8} {actual_verdict:<8} "
              f"{actual_final_state or '-':<17} {'yes' if passed else 'NO':<4}  {test_case['tests']}")
    print(f"\ntest strings: {passed_count}/{len(test_cases)} pass")
    return 0 if passed_count == len(test_cases) else 1


if __name__ == "__main__":
    sys.exit(main())
