"""Movie ticketing kiosk modelled as a deterministic finite automaton.

The automaton itself lives in model/kiosk.json as data. This package loads
it (dfa.py), minimizes it (minimize.py) and wraps it in a kiosk with seats
and payments (seats.py, payment.py, session.py), with a text interface
(cli.py) and a browser interface (web.py).
"""
