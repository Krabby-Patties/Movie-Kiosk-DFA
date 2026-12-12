"""Browser GUI, served by the Python standard library only.

  python -m kiosk --gui [--port 8000] [--fault capture|seat-race]

Runs an HTTP server on 127.0.0.1 and opens the default browser. The page
(web/index.html) holds no automaton logic: every click becomes a JSON
request that is turned into a call on the same KioskSession the CLI uses,
which feeds the DFA loaded from model/kiosk.json. One kiosk session per
server process.
"""

import json
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources

from .dfa import DFA
from .payment import ACCEPTED_DENOMINATIONS_IN_CENTS, format_money, parse_amount
from .seats import MAX_SEATS_PER_ORDER, SEAT_ROWS, SEATS_PER_ROW, parse_seats
from .session import KioskSession, ProtocolError

MAX_REQUEST_BODY_BYTES = 10_000  # a kiosk request is tiny
GUI_ACTIONS = ["movie", "seats", "cash", "cash/return", "pay", "dispense", "collect", "cancel", "reset"]


def split_amount_into_denominations(amount_in_cents):
    """Split a typed cash amount into accepted notes and coins, largest first, or return None."""
    denominations = []
    remaining_cents = amount_in_cents
    for denomination in sorted(ACCEPTED_DENOMINATIONS_IN_CENTS, reverse=True):
        while remaining_cents >= denomination:
            denominations.append(denomination)
            remaining_cents -= denomination
    if remaining_cents:
        return None
    return denominations


class GuiApp:
    """Holds the one KioskSession and turns browser requests into session calls."""

    def __init__(self, automaton=None, fault=None):
        self.automaton = automaton or DFA.load()
        self.fault = fault
        self.lock = threading.Lock()
        self.kiosk = KioskSession(self.automaton, fault=fault)
        self.notice = {"kind": "info", "text": "Welcome. Choose a movie to start."}

    def describe_kiosk(self):
        """Return everything the page needs to draw itself, as a dictionary."""
        kiosk = self.kiosk
        automaton = self.automaton
        current_state = kiosk.current_state
        selected_movie = kiosk.selected_movie
        in_error_state = current_state == "Error_Detected"
        actions_allowed = {
            "movie": kiosk.symbol_is_allowed("movie_selected"),
            "seats": kiosk.symbol_is_allowed("seats_chosen") or (
                in_error_state and kiosk.error_kind == "seats" and kiosk.symbol_is_allowed("error_resolved")),
            "pay": kiosk.symbol_is_allowed("payment_made") or (
                in_error_state and kiosk.error_kind == "payment" and kiosk.symbol_is_allowed("error_resolved")),
            "dispense": current_state == "Payment_Processed",
            "collect": current_state == "Ticket_Dispensed",
            "cancel": current_state not in ("Idle", "Ticket_Dispensed") and kiosk.symbol_is_allowed("reset"),
        }

        state_list = []
        for state in automaton.states:
            state_list.append({
                "name": state,
                "label": automaton.state_labels[state],
                "accepting": state in automaton.accepting_states,
                "trap": state in kiosk.trap_states,
                "current": state == current_state,
            })
        allowed_symbols = {}
        for symbol in automaton.alphabet:
            allowed_symbols[automaton.symbol_codes[symbol]] = kiosk.symbol_is_allowed(symbol)
        symbols_so_far = kiosk.symbols_so_far
        input_codes = []
        for symbol in symbols_so_far:
            input_codes.append(automaton.symbol_codes[symbol])
        history = []
        for state_before, symbol, state_after in kiosk.transition_history:
            history.append({"from": state_before, "symbol": automaton.symbol_codes[symbol], "to": state_after})
        movie_list = []
        for movie in kiosk.movies.values():
            movie_list.append({
                "id": movie.movie_id,
                "title": movie.title,
                "time": movie.time,
                "price": movie.price_cents,
                "price_text": format_money(movie.price_cents),
                "sold_out": len(movie.taken_seats) == len(movie.all_seats()),
                "selected": selected_movie is not None and movie.movie_id == selected_movie.movie_id,
            })
        denominations = []
        for denomination in sorted(ACCEPTED_DENOMINATIONS_IN_CENTS, reverse=True):
            denominations.append({"cents": denomination, "text": format_money(denomination)})
        payment_result = kiosk.payment_result
        payment_description = None
        if payment_result is not None:
            change_breakdown = []
            for denomination, count in sorted(payment_result.change_breakdown.items(), reverse=True):
                change_breakdown.append({"count": count, "text": format_money(denomination)})
            payment_description = {
                "method": payment_result.payment_method,
                "message": payment_result.message,
                "change": payment_result.change_in_cents,
                "change_text": format_money(payment_result.change_in_cents),
                "change_breakdown": change_breakdown,
            }
        tickets = []
        for ticket in kiosk.printed_tickets:
            tickets.append({"title": ticket.movie_title, "time": ticket.showing_time, "seat": ticket.seat,
                            "price_text": format_money(ticket.price_cents)})

        return {
            "state": current_state,
            "label": automaton.state_labels[current_state],
            "meaning": automaton.state_meanings.get(current_state, ""),
            "output": automaton.state_outputs.get(current_state, ""),
            "accepting": current_state in automaton.accepting_states,
            "states": state_list,
            "allowed_symbols": allowed_symbols,
            "last_symbol": automaton.symbol_codes[symbols_so_far[-1]] if symbols_so_far else None,
            "last_symbol_name": symbols_so_far[-1] if symbols_so_far else None,
            "input": input_codes,
            "history": history,
            "movies": movie_list,
            "grid": {
                "rows": list(SEAT_ROWS),
                "cols": SEATS_PER_ROW,
                "max_seats": MAX_SEATS_PER_ORDER,
                "taken": sorted(selected_movie.taken_seats) if selected_movie else [],
            },
            "seats": list(kiosk.seats_held_for_this_order),
            "total": kiosk.order_total_in_cents,
            "total_text": format_money(kiosk.order_total_in_cents),
            "cash": {
                "inserted": kiosk.cash_drawer.amount_inserted_in_cents,
                "inserted_text": format_money(kiosk.cash_drawer.amount_inserted_in_cents),
                "denominations": denominations,
            },
            "error": kiosk.error_kind,
            "error_detail": kiosk.error_detail,
            "payment": payment_description,
            "tickets": tickets,
            "actions": actions_allowed,
            "notice": self.notice,
        }

    def handle_action(self, action, request_body):
        """Run one action and return (HTTP status, kiosk description with the notice)."""
        with self.lock:
            status = 200
            try:
                if action == "movie":
                    self.choose_movie(request_body)
                elif action == "seats":
                    self.choose_seats(request_body)
                elif action == "cash":
                    self.insert_cash(request_body)
                elif action == "cash/return":
                    self.return_cash(request_body)
                elif action == "pay":
                    self.pay(request_body)
                elif action == "dispense":
                    self.print_tickets(request_body)
                elif action == "collect":
                    self.take_tickets(request_body)
                elif action == "cancel":
                    self.cancel_order(request_body)
                elif action == "reset":
                    self.reset_kiosk(request_body)
            except ProtocolError as error:
                status = 409
                self.notice = {"kind": "error", "text": f"Not allowed here: {error}"}
            except (ValueError, TypeError, KeyError) as error:
                status = 400
                self.notice = {"kind": "error", "text": f"Invalid input: {error}"}
            return status, self.describe_kiosk()

    def choose_movie(self, request_body):
        """Select the movie the customer clicked."""
        kiosk = self.kiosk
        history_length_before = len(kiosk.transition_history)
        kiosk.select_movie(int(request_body["movie_id"]))
        new_codes = []
        for symbol in kiosk.symbols_so_far[history_length_before:]:
            new_codes.append(kiosk.automaton.symbol_codes[symbol])
        self.notice = {"kind": "ok",
                       "text": f"{kiosk.selected_movie.title} selected ({' '.join(new_codes)}). Now pick your seats."}

    def choose_seats(self, request_body):
        """Hold the seats the customer confirmed, or report the seat error."""
        kiosk = self.kiosk
        seats = request_body.get("seats", [])
        if isinstance(seats, str):
            seats = parse_seats(seats)
        if not isinstance(seats, list) or not seats:
            raise ValueError("select at least one seat")
        seat_texts = []
        for seat in seats:
            seat_texts.append(str(seat))
        seats = parse_seats(",".join(seat_texts))
        seats_held = kiosk.choose_seats(seats)
        if seats_held:
            self.notice = {"kind": "ok", "text": f"Holding {', '.join(seats)}. "
                                                 f"Total {format_money(kiosk.order_total_in_cents)}; choose how to pay."}
        else:
            self.notice = {"kind": "error", "text": kiosk.error_detail}

    def insert_cash(self, request_body):
        """Insert cash, and settle the payment once the inserted cash covers the total, as the CLI does."""
        kiosk = self.kiosk
        if not self.describe_kiosk()["actions"]["pay"]:
            raise ProtocolError("payment is not possible in this state")
        amount_in_cents = parse_amount(str(request_body.get("amount", "")))
        denominations = split_amount_into_denominations(amount_in_cents)
        if denominations is None:
            accepted_text = ", ".join(format_money(denomination) for denomination in ACCEPTED_DENOMINATIONS_IN_CENTS)
            raise ValueError(f"{format_money(amount_in_cents)} cannot be made from accepted notes and coins "
                             f"({accepted_text})")
        for denomination in denominations:
            kiosk.cash_drawer.insert(denomination)
        if kiosk.cash_drawer.amount_inserted_in_cents < kiosk.order_total_in_cents:
            inserted_so_far = kiosk.cash_drawer.amount_inserted_in_cents
            still_needed = kiosk.order_total_in_cents - inserted_so_far
            self.notice = {"kind": "info", "text": f"Inserted {format_money(amount_in_cents)}; "
                                                   f"{format_money(inserted_so_far)} of "
                                                   f"{format_money(kiosk.order_total_in_cents)}. "
                                                   f"Insert {format_money(still_needed)} more."}
            return
        payment_result = kiosk.pay("cash")
        if payment_result.succeeded:
            change_text = f"; change {format_money(payment_result.change_in_cents)}" if payment_result.change_in_cents else ""
            self.notice = {"kind": "ok", "text": "Cash accepted" + change_text + ". Press Print tickets."}
        else:
            self.notice = {"kind": "error", "text": f"Payment failed: {payment_result.message}"}

    def return_cash(self, request_body):
        """Give back the cash inserted so far."""
        returned_amount = self.kiosk.cash_drawer.return_inserted_cash()
        if returned_amount:
            self.notice = {"kind": "info", "text": f"{format_money(returned_amount)} returned."}
        else:
            self.notice = {"kind": "info", "text": "No cash inserted."}

    def pay(self, request_body):
        """Pay by card or e-wallet."""
        kiosk = self.kiosk
        if kiosk.cash_drawer.amount_inserted_in_cents:
            kiosk.cash_drawer.return_inserted_cash()  # switching away from cash returns inserted money
        payment_method = str(request_body.get("method", ""))
        payment_detail = str(request_body.get("detail", ""))
        payment_result = kiosk.pay(payment_method, payment_detail)
        if payment_result.succeeded:
            self.notice = {"kind": "ok", "text": f"Payment OK ({payment_result.message}). Press Print tickets."}
        else:
            self.notice = {"kind": "error", "text": f"Payment failed: {payment_result.message}"}

    def print_tickets(self, request_body):
        """Print the tickets."""
        tickets = self.kiosk.dispense_tickets()
        if tickets is None:
            self.notice = {"kind": "error", "text": self.kiosk.error_detail}
        else:
            self.notice = {"kind": "ok", "text": f"{len(tickets)} ticket(s) printed. Collect them to finish."}

    def take_tickets(self, request_body):
        """The customer takes the tickets, which ends the order."""
        self.kiosk.collect_tickets()
        self.notice = {"kind": "ok", "text": "Thank you. Enjoy the movie!"}

    def cancel_order(self, request_body):
        """Cancel the order and refund anything paid."""
        refund_message = self.kiosk.cancel_order()
        self.notice = {"kind": "info", "text": "Order cancelled" + (f"; {refund_message}" if refund_message else "") + "."}

    def reset_kiosk(self, request_body):
        """Start a fresh kiosk with the original seat maps, wallets and fault."""
        self.kiosk = KioskSession(self.automaton, fault=self.fault)
        self.notice = {"kind": "info", "text": "Kiosk reset. Choose a movie to start."}


def make_request_handler(gui_app):
    """Return an HTTP handler class that serves the page and the JSON actions for this app."""

    class KioskRequestHandler(BaseHTTPRequestHandler):
        server_version = "KioskGUI/1.0"

        def log_message(self, format_string, *args):
            """Stay quiet so the demo terminal stays readable."""

        def send_response_body(self, status, payload, content_type="application/json; charset=utf-8"):
            """Send one response, JSON unless the payload is already bytes."""
            if isinstance(payload, bytes):
                body = payload
            else:
                body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            """Serve the page or the current kiosk state."""
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                page = resources.files("kiosk").joinpath("web/index.html").read_bytes()
                self.send_response_body(200, page, "text/html; charset=utf-8")
            elif path == "/api/state":
                with gui_app.lock:
                    self.send_response_body(200, gui_app.describe_kiosk())
            else:
                self.send_response_body(404, {"error": "not found"})

        def do_POST(self):
            """Run one GUI action sent as JSON."""
            path = self.path.split("?", 1)[0]
            if not path.startswith("/api/"):
                self.send_response_body(404, {"error": "not found"})
                return
            action = path[len("/api/"):]
            if action not in GUI_ACTIONS:
                self.send_response_body(404, {"error": f"unknown action {action}"})
                return
            try:
                body_length = int(self.headers.get("Content-Length") or 0)
                if body_length > MAX_REQUEST_BODY_BYTES:
                    self.send_response_body(413, {"error": "request too large"})
                    return
                request_body = json.loads(self.rfile.read(body_length) or b"{}")
                if not isinstance(request_body, dict):
                    raise ValueError("body must be a JSON object")
            except (ValueError, json.JSONDecodeError):
                self.send_response_body(400, {"error": "body must be a JSON object"})
                return
            status, kiosk_description = gui_app.handle_action(action, request_body)
            self.send_response_body(status, kiosk_description)

    return KioskRequestHandler


def serve(port=8000, fault=None, open_browser=True, automaton=None):
    """Serve the GUI on 127.0.0.1 until Ctrl+C."""
    gui_app = GuiApp(automaton, fault)
    try:
        server = ThreadingHTTPServer(("127.0.0.1", port), make_request_handler(gui_app))
    except OSError as error:
        print(f"error: cannot listen on 127.0.0.1:{port}: {error}")
        return 3
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    print(f"Kiosk GUI running at {url}  (Ctrl+C to stop)", flush=True)
    if open_browser:
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nKiosk GUI stopped.")
    finally:
        server.server_close()
    return 0
