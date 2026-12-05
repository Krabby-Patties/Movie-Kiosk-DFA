"""A kiosk session: the DFA plus the data the DFA deliberately does not hold.

Every customer action is translated into one input symbol (two for a
successful payment retry: error_resolved then payment_made) and fed to the
automaton loaded from model/kiosk.json. The session never decides the next
state itself; it only asks the DFA.

Data kept outside the finite control:
  * money inserted, change owed and refunds, because unbounded amounts
    would need unboundedly many states;
  * which seats are held and which are taken, because a 40-seat map has
    2^40 possible configurations;
  * why the last error happened (seats or payment), because minimization
    shows that one error state per reason adds nothing to the language.
"""

from .dfa import DFA
from .payment import CashDrawer, EWallet, charge_card, format_money
from .seats import default_movies

FAULTS_THAT_CAN_BE_INJECTED = ("capture", "seat-race")


class ProtocolError(RuntimeError):
    """The action would send the DFA into its trap state, so it is refused."""


class Ticket:
    """One printed ticket."""

    def __init__(self, movie_title, showing_time, seat, price_cents):
        self.movie_title = movie_title
        self.showing_time = showing_time
        self.seat = seat
        self.price_cents = price_cents

    def __str__(self):
        return (f"[TICKET] {self.movie_title} | {self.showing_time} | seat {self.seat} | "
                f"{format_money(self.price_cents)}")


class KioskSession:
    """One customer's visit to the kiosk, driven by the DFA."""

    def __init__(self, automaton=None, fault=None):
        self.automaton = automaton or DFA.load()
        self.current_state = self.automaton.start_state
        self.trap_states = set(self.automaton.trap_states())
        self.movies = default_movies()
        self.cash_drawer = CashDrawer()
        self.e_wallet = EWallet()
        if fault is not None and fault not in FAULTS_THAT_CAN_BE_INJECTED:
            raise ValueError(f"fault must be one of {FAULTS_THAT_CAN_BE_INJECTED}")
        self.fault_to_inject = fault  # used once, when tickets are printed (demo only)
        self.transition_history = []  # (state_before, input_symbol, state_after)
        self.clear_order()

    def clear_order(self):
        """Forget the current order."""
        self.selected_movie = None
        self.seats_held_for_this_order = []
        self.payment_result = None
        self.error_kind = None  # "seats" or "payment"
        self.error_detail = ""
        self.printed_tickets = []

    def symbol_is_allowed(self, input_symbol):
        """Return True if the symbol does not lead from the current state to the trap."""
        return self.automaton.next_state(self.current_state, input_symbol) not in self.trap_states

    def refuse_if_not_allowed(self, input_symbol):
        """Raise ProtocolError if the symbol would lead to the trap."""
        if not self.symbol_is_allowed(input_symbol):
            raise ProtocolError(f"{input_symbol} is not valid in state {self.current_state}")

    def send_symbol(self, input_symbol):
        """Feed one symbol to the DFA and move to the next state. Refuses symbols that lead to the trap."""
        self.refuse_if_not_allowed(input_symbol)
        next_state = self.automaton.next_state(self.current_state, input_symbol)
        self.transition_history.append((self.current_state, input_symbol, next_state))
        self.current_state = next_state
        return next_state

    @property
    def symbols_so_far(self):
        symbols = []
        for state_before, input_symbol, state_after in self.transition_history:
            symbols.append(input_symbol)
        return symbols

    @property
    def order_total_in_cents(self):
        if self.selected_movie is None:
            return 0
        return self.selected_movie.price_cents * len(self.seats_held_for_this_order)

    def select_movie(self, movie_id):
        """Choose a movie (movie_selected), starting a new order."""
        if movie_id not in self.movies:
            raise ValueError(f"no movie number {movie_id}")
        self.refuse_if_not_allowed("movie_selected")
        self.cash_drawer.return_inserted_cash()
        self.clear_order()
        self.selected_movie = self.movies[movie_id]
        return self.send_symbol("movie_selected")

    def choose_seats(self, requested_seats):
        """Choose seats: seats_chosen, or error_resolved after a seat error; taken seats send seats_unavailable.

        Returns True if the seats are now held.
        """
        if self.selected_movie is None:
            raise ProtocolError("choose a movie first")
        fixing_a_seat_error = self.current_state == "Error_Detected"
        if fixing_a_seat_error and self.error_kind != "seats":
            raise ProtocolError("this is a payment error: retry the payment or cancel")
        seats_are_free = self.selected_movie.seats_are_free(requested_seats)
        if not seats_are_free:
            input_symbol = "seats_unavailable"
        elif fixing_a_seat_error:
            input_symbol = "error_resolved"
        else:
            input_symbol = "seats_chosen"
        self.refuse_if_not_allowed(input_symbol)
        if seats_are_free:
            self.seats_held_for_this_order = list(requested_seats)
            self.error_kind = None
            self.error_detail = ""
        else:
            taken_seats = sorted(set(requested_seats) & self.selected_movie.taken_seats)
            self.error_kind = "seats"
            self.error_detail = f"seat(s) {', '.join(taken_seats)} already taken"
        self.send_symbol(input_symbol)
        return seats_are_free

    def pay(self, payment_method, payment_detail=""):
        """Pay the total. Cash must already be in the drawer.

        After a payment error, a successful retry sends error_resolved and then payment_made.
        """
        retrying_after_payment_error = self.current_state == "Error_Detected"
        if retrying_after_payment_error and self.error_kind != "payment":
            raise ProtocolError("this is a seat error: choose other seats first")
        self.refuse_if_not_allowed("error_resolved" if retrying_after_payment_error else "payment_made")
        total_in_cents = self.order_total_in_cents
        if payment_method == "cash":
            payment_result = self.cash_drawer.settle(total_in_cents)
        elif payment_method == "card":
            payment_result = charge_card(payment_detail, total_in_cents)  # ValueError = bad input, no symbol
        elif payment_method == "e-wallet":
            payment_result = self.e_wallet.charge(payment_detail, total_in_cents)
        else:
            raise ValueError(f"unknown payment method {payment_method!r}")
        if payment_result.succeeded:
            if retrying_after_payment_error:
                self.send_symbol("error_resolved")
            self.payment_result = payment_result
            self.error_kind = None
            self.error_detail = ""
            self.send_symbol("payment_made")
        else:
            self.error_kind = "payment"
            self.error_detail = payment_result.message
            self.send_symbol("payment_failed")
        return payment_result

    def refund_payment(self):
        """Refund the payment if one was made, and return a message describing the refund."""
        payment_result = self.payment_result
        self.payment_result = None
        if payment_result is None:
            return ""
        if payment_result.payment_method == "cash":
            for denomination, count in payment_result.change_breakdown.items():  # change was never paid out
                self.cash_drawer.change_inventory[denomination] = (
                    self.cash_drawer.change_inventory.get(denomination, 0) + count)
            refund_message = f"{format_money(payment_result.amount_tendered_in_cents)} cash returned"
        elif payment_result.payment_method == "e-wallet":
            self.e_wallet.refund(payment_result.account, payment_result.amount_charged_in_cents)
            refund_message = f"{format_money(payment_result.amount_charged_in_cents)} refunded to {payment_result.account}"
        else:
            refund_message = f"{format_money(payment_result.amount_charged_in_cents)} card charge reversed"
        return refund_message

    def dispense_tickets(self):
        """In Payment_Processed, print the tickets (ticket_dispensed), unless an injected fault stops it.

        Returns the tickets, or None if a fault sent the kiosk to the error state.
        """
        if self.current_state != "Payment_Processed":
            raise ProtocolError(f"nothing to dispense in state {self.current_state}")
        fault = self.fault_to_inject
        self.fault_to_inject = None
        if fault == "capture":
            self.refuse_if_not_allowed("payment_failed")
            refund_message = self.refund_payment()
            self.error_kind = "payment"
            self.error_detail = f"payment capture failed at the bank; {refund_message}"
            self.send_symbol("payment_failed")
            return None
        if fault == "seat-race":
            self.refuse_if_not_allowed("seats_unavailable")
            refund_message = self.refund_payment()
            self.selected_movie.taken_seats |= set(self.seats_held_for_this_order)  # another kiosk sold them first
            self.error_kind = "seats"
            self.error_detail = (f"seat(s) {', '.join(self.seats_held_for_this_order)} were sold at another kiosk; "
                                 f"{refund_message}")
            self.seats_held_for_this_order = []
            self.send_symbol("seats_unavailable")
            return None
        self.refuse_if_not_allowed("ticket_dispensed")
        self.selected_movie.taken_seats |= set(self.seats_held_for_this_order)
        self.printed_tickets = []
        for seat in self.seats_held_for_this_order:
            self.printed_tickets.append(Ticket(self.selected_movie.title, self.selected_movie.time, seat,
                                               self.selected_movie.price_cents))
        self.send_symbol("ticket_dispensed")
        return self.printed_tickets

    def cancel_order(self):
        """Send reset from an active state: cancel the order and refund anything paid."""
        self.refuse_if_not_allowed("reset")
        refund_message = self.refund_payment()
        returned_cash = self.cash_drawer.return_inserted_cash()
        if returned_cash:
            if refund_message:
                refund_message += "; "
            refund_message += f"{format_money(returned_cash)} cash returned"
        self.send_symbol("reset")
        self.clear_order()
        return refund_message

    def collect_tickets(self):
        """Send reset from Ticket_Dispensed: the customer took the tickets."""
        if self.current_state != "Ticket_Dispensed":
            raise ProtocolError("no tickets to collect")
        self.send_symbol("reset")
        self.clear_order()
