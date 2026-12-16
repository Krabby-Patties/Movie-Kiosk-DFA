"""Reproduce the formal model tables, test output, traces and minimization evidence.

Run from the repository root: python -m tests.generate_results
This supporting script was prepared with assistance from ChatGPT.
"""

import io
import json
from contextlib import redirect_stdout
from pathlib import Path

from .run_test_table import main as run_test_table
from kiosk.dfa import DFA
from kiosk.minimize import table_filling

ROOT = Path(__file__).resolve().parents[1]
RESULTS = ROOT / "results"

TRACES = (
    ("Normal purchase", "m s p t x"),
    ("Error and recovery (payment declined, then retried)", "m s f r p t"),
    ("Topic case: error edge out of Payment_Processed (seat sold mid-payment)",
     "m s p u r p t x"),
    ("Rejected: new order before the tickets are taken", "m s p t m x"),
)


def save_text(name, lines):
    """Write machine-generated evidence as UTF-8 text."""
    (RESULTS / name).write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_formal_model(automaton):
    """Record the alphabet and total transition table used in the report."""
    model = json.loads((ROOT / "model" / "kiosk.json").read_text(encoding="utf-8"))
    lines = ["Alphabet (code, symbol, meaning):"]
    for symbol in model["alphabet"]:
        lines.append(f"{symbol['code']}\t{symbol['symbol']}\t{symbol.get('meaning', '')}")
    lines += ["", "Complete transition table:",
              "state\t" + "\t".join(automaton.symbol_codes[s] for s in automaton.alphabet)]
    for state in automaton.states:
        marker = ("->" if state == automaton.start_state else "") + (
            "*" if state in automaton.accepting_states else "")
        row = [automaton.state_labels[automaton.next_state(state, s)] for s in automaton.alphabet]
        lines.append(f"{marker}{automaton.state_labels[state]} {state}\t" + "\t".join(row))
    lines.append(f"Total cells: {len(automaton.states) * len(automaton.alphabet)}")
    save_text("formal_model.txt", lines)


def write_minimization(automaton, file_name, model_name):
    """Write every marked pair, shortest suffix, equivalent pair and quotient table."""
    result = table_filling(automaton)
    lines = [f"Table-filling minimization of {model_name}",
             f"states before: {result.states_before}",
             f"unreachable states: {', '.join(result.unreachable_states) or 'none'}",
             f"pairs checked: {len(result.marked_pairs) + len(result.equivalent_pairs)}",
             f"rounds that marked new pairs: {result.rounds}"]
    for (left, right), (round_number, suffix) in sorted(
        result.marked_pairs.items(), key=lambda entry: (entry[1][0], entry[0])
    ):
        shown_suffix = " ".join(automaton.symbol_codes[s] for s in suffix) or "ε"
        lines.append(f"  round {round_number}: {left} / {right} distinguished by '{shown_suffix}'")
    pairs = [f"{left} / {right}" for left, right in result.equivalent_pairs]
    lines.append("indistinguishable pairs: " + ("; ".join(pairs) or "none"))
    lines.append("blocks: " + " | ".join("{" + ", ".join(block) + "}" for block in result.blocks))
    lines.append(f"states after: {result.states_after}")

    # The quotient automaton is defined by the blocks, with transitions to blocks.
    block_for = {state: index for index, block in enumerate(result.blocks)
                 for state in block}
    lines += ["", "Merged transition table (B0, B1, ... denote the blocks above):",
              "block\t" + "\t".join(automaton.symbol_codes[s] for s in automaton.alphabet)]
    for index, block in enumerate(result.blocks):
        representative = block[0]
        marker = ("->" if automaton.start_state in block else "") + (
            "*" if representative in automaton.accepting_states else "")
        destinations = [f"B{block_for[automaton.next_state(representative, s)]}"
                        for s in automaton.alphabet]
        lines.append(f"{marker}B{index}\t" + "\t".join(destinations))
    save_text(file_name, lines)


def main():
    RESULTS.mkdir(exist_ok=True)
    automaton = DFA.load()
    write_formal_model(automaton)

    capture = io.StringIO()
    with redirect_stdout(capture):
        status = run_test_table()
    output = capture.getvalue()
    (RESULTS / "test_table.txt").write_text(output, encoding="utf-8")
    print(output, end="")

    lines = []
    for description, symbols in TRACES:
        lines += [f"{description}: {symbols}",
                  "  " + automaton.format_trace(automaton.run(symbols))]
    save_text("traces.txt", lines)

    write_minimization(automaton, "minimization.txt", "kiosk.json")
    draft = DFA.load(ROOT / "model" / "kiosk_draft.json")
    write_minimization(draft, "minimization_draft.txt", "kiosk_draft.json")
    print("Evidence written to results/.")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
