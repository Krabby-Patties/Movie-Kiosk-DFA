"""Showings and seat maps.

Seat availability is data, not DFA state: the kiosk looks the seats up here
and then feeds seats_chosen or seats_unavailable to the automaton.
"""

import re

SEAT_ROWS = "ABCDE"
SEATS_PER_ROW = 8
MAX_SEATS_PER_ORDER = 8


class Movie:
    """One showing, with the seats that are already taken."""

    def __init__(self, movie_id, title, time, price_cents, taken_seats=None):
        self.movie_id = movie_id
        self.title = title
        self.time = time
        self.price_cents = price_cents
        self.taken_seats = set(taken_seats or [])

    def all_seats(self):
        """Return every seat name in the theater, such as A1."""
        seat_names = []
        for row_letter in SEAT_ROWS:
            for seat_number in range(1, SEATS_PER_ROW + 1):
                seat_names.append(f"{row_letter}{seat_number}")
        return seat_names

    def seats_are_free(self, requested_seats):
        """Return True if none of the requested seats is taken."""
        for seat in requested_seats:
            if seat in self.taken_seats:
                return False
        return True

    def seat_map(self, seats_held_for_this_order=()):
        """Return the seat map as text for the command-line kiosk."""
        column_numbers = []
        for seat_number in range(1, SEATS_PER_ROW + 1):
            column_numbers.append(str(seat_number))
        lines = ["      " + " ".join(column_numbers) + "   (X taken, H yours)"]
        for row_letter in SEAT_ROWS:
            cells = []
            for seat_number in range(1, SEATS_PER_ROW + 1):
                seat = f"{row_letter}{seat_number}"
                if seat in seats_held_for_this_order:
                    cells.append("H")
                elif seat in self.taken_seats:
                    cells.append("X")
                else:
                    cells.append(".")
            lines.append(f"   {row_letter}  " + " ".join(cells))
        lines.append("        ---- SCREEN ----")
        return "\n".join(lines)


def default_movies():
    """Return the three showings. Showing 3 is sold out so the error path is easy to demo."""
    first_movie = Movie(1, "The Last Automaton", "7:00 PM", 1250, {"C4", "C5", "D4", "D5"})
    second_movie = Movie(2, "Pumping Lemma: Reloaded (matinee)", "1:30 PM", 975, {"A1", "A2"})
    third_movie = Movie(3, "Halting Problem", "9:45 PM", 1500)
    third_movie.taken_seats = set(third_movie.all_seats())
    movies_by_id = {}
    for movie in (first_movie, second_movie, third_movie):
        movies_by_id[movie.movie_id] = movie
    return movies_by_id


SEAT_NAME_PATTERN = re.compile(r"^([A-Ea-e])([1-8])$")


def parse_seats(text):
    """Turn 'a1, A2 b3' into ['A1', 'A2', 'B3']; raise ValueError with a clear message."""
    tokens = []
    for token in re.split(r"[\s,]+", text.strip()):
        if token:
            tokens.append(token)
    if not tokens:
        raise ValueError("enter at least one seat, e.g. B3 or B3,B4")
    seats = []
    for token in tokens:
        match = SEAT_NAME_PATTERN.match(token)
        if not match:
            raise ValueError(f"'{token}' is not a seat; rows are A-E and seats 1-{SEATS_PER_ROW}")
        seat = match.group(1).upper() + match.group(2)
        if seat in seats:
            raise ValueError(f"seat {seat} listed twice")
        seats.append(seat)
    if len(seats) > MAX_SEATS_PER_ORDER:
        raise ValueError(f"at most {MAX_SEATS_PER_ORDER} seats per transaction")
    return seats
