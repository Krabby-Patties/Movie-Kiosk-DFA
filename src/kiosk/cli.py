"""Command-line interface.

  python -m kiosk                      interactive kiosk (cash, card, e-wallet)
  python -m kiosk --run "m s p t x"    run the DFA on a symbol string and print the trace
  python -m kiosk --table              print the transition table from model/kiosk.json
  python -m kiosk --fault capture      interactive, with one payment-capture failure injected

Exit codes for --run: 0 accept, 1 reject, 2 input not over the alphabet.
"""

import argparse
import json
import sys

from .dfa import DEFAULT_MODEL_FILE, DFA, ModelError, UnknownSymbolError
from .payment import ACCEPTED_DENOMINATIONS_IN_CENTS, DECLINED_TEST_CARD_NUMBER, format_money, parse_amount
from .seats import parse_seats
from .session import FAULTS_THAT_CAN_BE_INJECTED, KioskSession, ProtocolError

BANNER = """
==========================================================
  CS 3110 Group 9 - Movie Ticketing Kiosk (DFA-driven)
  q = quit at any prompt, x = cancel the current order
=========================================================="""


def format_transition_table(automaton):
    """Return the transition table as aligned text, marking the start and accepting states."""
    header = ["state"]
    for symbol in automaton.alphabet:
        header.append(automaton.symbol_codes[symbol])
    rows = []
    for state in automaton.states:
        start_mark = "->" if state == automaton.start_state else "  "
        accepting_mark = "*" if state in automaton.accepting_states else " "
        row = [f"{start_mark}{accepting_mark}{automaton.state_labels[state]} {state}"]
        for symbol in automaton.alphabet:
            row.append(automaton.state_labels[automaton.next_state(state, symbol)])
        rows.append(row)
    first_column_width = 0
    for row in rows + [header]:
        first_column_width = max(first_column_width, len(row[0]))
    lines = []
    for row in [header] + rows:
        cells = [row[0].ljust(first_column_width)]
        for cell in row[1:]:
            cells.append(cell.rjust(3))
        lines.append("  ".join(cells))
    legend_parts = []
    for symbol in automaton.alphabet:
        legend_parts.append(f"{automaton.symbol_codes[symbol]}={symbol}")
    lines.append("(-> start, * accepting)")
    lines.append("  ".join(legend_parts))
    return "\n".join(lines)


def run_input_string(automaton, input_text):
    """Run the DFA on one input string, print the trace and verdict, and return the exit code."""
    try:
        result = automaton.run(input_text)
    except UnknownSymbolError as error:
        print(f"input : {input_text}")
        print(f"result: REJECT (input error) - {error}")
        return 2
    shown_symbols = []
    for symbol in result.input_symbols:
        shown_symbols.append(automaton.symbol_codes[symbol])
    shown_input = " ".join(shown_symbols) or "ε (empty string)"
    print(f"input : {shown_input}")
    print(f"trace : {automaton.format_trace(result)}")
    final_state = result.final_state
    accepting_text = "in F" if result.accepted else "not in F"
    verdict = "ACCEPT" if result.accepted else "REJECT"
    print(f"result: {verdict} (final state {final_state} = {automaton.state_labels[final_state]}, {accepting_text})")
    return 0 if result.accepted else 1


class QuitRequested(Exception):
    """The customer typed q at a prompt."""


def run_interactive_kiosk(kiosk):
    """Run the text kiosk until the customer quits."""
    print(BANNER)
    while True:
        try:
            handle_one_prompt(kiosk)
        except QuitRequested:
            print("Goodbye.")
            return 0
        except (EOFError, KeyboardInterrupt):
            if kiosk.current_state not in ("Idle", "Ticket_Dispensed"):
                refund_message = kiosk.cancel_order()
                print(f"\n[session ended - order cancelled{': ' + refund_message if refund_message else ''}]")
            print("\nGoodbye.")
            return 0


def read_answer(kiosk, prompt_text):
    """Read one answer; q quits, cancelling an order in progress."""
    answer = input(prompt_text).strip()
    if answer.lower() in ("q", "quit", "exit"):
        if kiosk.current_state not in ("Idle", "Ticket_Dispensed"):
            refund_message = kiosk.cancel_order()
            if refund_message:
                print(f"  refund: {refund_message}")
        raise QuitRequested
    return answer


def cancel_and_report(kiosk):
    """Cancel the order and print what was refunded."""
    refund_message = kiosk.cancel_order()
    print("  order cancelled" + (f"; {refund_message}" if refund_message else ""))


def ask_for_movie(kiosk, prompt_text="Movie number: "):
    """Show the movie list and select the movie the customer types."""
    for movie in kiosk.movies.values():
        sold_out_text = "  (sold out)" if len(movie.taken_seats) == len(movie.all_seats()) else ""
        print(f"  {movie.movie_id}) {movie.title:<34} {movie.time:>8}  {format_money(movie.price_cents)}{sold_out_text}")
    answer = read_answer(kiosk, prompt_text)
    if answer.lower() == "x" and kiosk.current_state != "Idle":
        cancel_and_report(kiosk)
        return
    try:
        kiosk.select_movie(int(answer))
        print(f"  -> {kiosk.selected_movie.title} selected")
    except ValueError:
        print(f"  ! '{answer}' is not a movie number; enter 1-{len(kiosk.movies)}")


def choose_seats_from_text(kiosk, seats_text):
    """Parse the typed seats and try to hold them."""
    try:
        requested_seats = parse_seats(seats_text)
    except ValueError as error:
        print(f"  ! {error}")
        return
    if kiosk.choose_seats(requested_seats):
        seat_count = len(requested_seats)
        print(f"  -> holding {', '.join(requested_seats)}: {seat_count} x "
            f"{format_money(kiosk.selected_movie.price_cents)} = {format_money(kiosk.order_total_in_cents)}")
    else:
        print(f"  ! {kiosk.error_detail}")

