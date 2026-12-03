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

