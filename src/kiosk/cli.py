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


def take_payment(kiosk, payment_choice):
    """Take a payment with the chosen method: 1 cash, 2 card, 3 e-wallet."""
    total_in_cents = kiosk.order_total_in_cents
    if payment_choice == "1":
        accepted_text = ", ".join(format_money(denomination) for denomination in ACCEPTED_DENOMINATIONS_IN_CENTS)
        print("  Cash accepted: " + accepted_text + "  ('stop' returns your money)")
        while kiosk.cash_drawer.amount_inserted_in_cents < total_in_cents:
            inserted_text = format_money(kiosk.cash_drawer.amount_inserted_in_cents)
            answer = read_answer(kiosk, f"  Insert [{inserted_text} of {format_money(total_in_cents)}]: ")
            if answer.lower() in ("stop", "x"):
                print(f"  {format_money(kiosk.cash_drawer.return_inserted_cash())} returned")
                return
            try:
                kiosk.cash_drawer.insert(parse_amount(answer))
            except ValueError as error:
                print(f"  ! rejected and returned: {error}")
        payment_result = kiosk.pay("cash")
    elif payment_choice == "2":
        print(f"  (demo: 4242 4242 4242 4242 approves, {DECLINED_TEST_CARD_NUMBER} is declined)")
        card_number = read_answer(kiosk, "  Card number: ")
        try:
            payment_result = kiosk.pay("card", card_number)
        except ValueError as error:
            print(f"  ! {error}")
            return
    elif payment_choice == "3":
        print("  (demo wallets: alice@pay has $100.00, bob@pay has $5.00)")
        wallet_id = read_answer(kiosk, "  Wallet ID: ")
        try:
            payment_result = kiosk.pay("e-wallet", wallet_id)
        except ValueError as error:
            print(f"  ! {error}")
            return
    else:
        print(f"  ! '{payment_choice}' is not an option")
        return
    if payment_result.succeeded:
        change_text = f", change due {format_money(payment_result.change_in_cents)}" if payment_result.change_in_cents else ""
        print(f"  -> payment OK ({payment_result.message}){change_text}")
    else:
        print(f"  ! payment failed: {payment_result.message}")


def handle_one_prompt(kiosk):
    """Show the current state and handle one customer action, depending on the state."""
    current_state = kiosk.current_state
    print(f"\n[{kiosk.automaton.state_labels[current_state]} {current_state}] {kiosk.automaton.state_outputs.get(current_state, '')}")
    if current_state == "Idle":
        ask_for_movie(kiosk, "Choose a movie number: ")
    elif current_state == "Movie_Selected":
        print(kiosk.selected_movie.seat_map(kiosk.seats_held_for_this_order))
        answer = read_answer(kiosk, "Seats (e.g. B3,B4), m = other movie, x = cancel: ")
        if answer.lower() == "x":
            cancel_and_report(kiosk)
        elif answer.lower() == "m":
            ask_for_movie(kiosk)
        else:
            choose_seats_from_text(kiosk, answer)
    elif current_state == "Seats_Chosen":
        print(f"  {kiosk.selected_movie.title} {kiosk.selected_movie.time}, "
            f"seats {', '.join(kiosk.seats_held_for_this_order)}, total {format_money(kiosk.order_total_in_cents)}")
        answer = read_answer(kiosk, "Pay: 1 cash, 2 card, 3 e-wallet | s = change seats, m = other movie, x = cancel: ")
        if answer.lower() == "x":
            cancel_and_report(kiosk)
        elif answer.lower() == "m":
            ask_for_movie(kiosk)
        elif answer.lower() == "s":
            print(kiosk.selected_movie.seat_map(kiosk.seats_held_for_this_order))
            choose_seats_from_text(kiosk, read_answer(kiosk, "New seats: "))
        else:
            take_payment(kiosk, answer)
    elif current_state == "Payment_Processed":
        print("  printing tickets ...")
        if kiosk.dispense_tickets() is None:
            print(f"  ! {kiosk.error_detail}")
    elif current_state == "Ticket_Dispensed":
        for ticket in kiosk.printed_tickets:
            print("  " + str(ticket))
        payment_result = kiosk.payment_result
        if payment_result and payment_result.change_in_cents:
            change_parts = []
            for denomination, count in sorted(payment_result.change_breakdown.items(), reverse=True):
                change_parts.append(f"{count} x {format_money(denomination)}")
            print(f"  [CHANGE] {format_money(payment_result.change_in_cents)} = {', '.join(change_parts)}")
        read_answer(kiosk, "Press Enter to take your tickets: ")
        kiosk.collect_tickets()
        print("  Enjoy the movie!")
    elif current_state == "Error_Detected":
        print(f"  ! error: {kiosk.error_detail}")
        if kiosk.error_kind == "seats":
            print(kiosk.selected_movie.seat_map())
            answer = read_answer(kiosk, "Recover: enter other seats, m = other movie, x = cancel: ")
        else:
            answer = read_answer(kiosk, "Recover: retry with 1 cash, 2 card, 3 e-wallet | m = other movie, x = cancel: ")
        if answer.lower() == "x":
            cancel_and_report(kiosk)
        elif answer.lower() == "m":
            ask_for_movie(kiosk)
        elif kiosk.error_kind == "seats":
            choose_seats_from_text(kiosk, answer)
        else:
            take_payment(kiosk, answer)
    else:  # the trap state; the CLI refuses every action that leads here
        raise ProtocolError(f"kiosk reached {current_state}")


def main(argv=None):
    """Parse the command line and start the requested mode."""
    parser = argparse.ArgumentParser(prog="python -m kiosk", description="DFA-driven movie ticketing kiosk")
    parser.add_argument("--run", metavar="SYMBOLS",
                        help='run the DFA on a string of symbols or codes, e.g. --run "m s p t x"')
    parser.add_argument("--table", action="store_true", help="print the transition table and exit")
    parser.add_argument("--model", default=str(DEFAULT_MODEL_FILE), help="model JSON file (default model/kiosk.json)")
    parser.add_argument("--fault", choices=FAULTS_THAT_CAN_BE_INJECTED,
                        help="inject one fault when tickets are printed (shows the error edges out of Payment_Processed)")
    parser.add_argument("--gui", action="store_true", help="open the browser GUI (local web server)")
    parser.add_argument("--port", type=int, default=8000, help="port for --gui (default 8000; 0 picks a free port)")
    parser.add_argument("--no-browser", action="store_true", help="with --gui, do not open the browser automatically")
    arguments = parser.parse_args(argv)
    try:
        automaton = DFA.load(arguments.model)
    except (OSError, ModelError, json.JSONDecodeError) as error:
        print(f"error: cannot load model {arguments.model}: {error}", file=sys.stderr)
        return 3
    if arguments.table:
        print(format_transition_table(automaton))
        return 0
    if arguments.run is not None:
        return run_input_string(automaton, arguments.run)
    if arguments.gui:
        from .web import serve
        return serve(arguments.port, fault=arguments.fault, open_browser=not arguments.no_browser, automaton=automaton)
    return run_interactive_kiosk(KioskSession(automaton, fault=arguments.fault))
