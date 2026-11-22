"""Load the DFA from model/kiosk.json, check that it is a DFA, and run input strings.

The JSON file holds the whole machine M = (Q, Sigma, delta, q0, F). No
transition is written in the code: this file only reads the table, checks
that it is total and deterministic with no epsilon moves, and follows it
one symbol at a time.
"""

import json
import re
from pathlib import Path

DEFAULT_MODEL_FILE = Path(__file__).resolve().parents[2] / "model" / "kiosk.json"

# Spellings that would mean an epsilon move, which a DFA may not have.
EPSILON_SPELLINGS = ["", "-", "eps", "epsilon", "ε", "lambda", "λ"]


class ModelError(ValueError):
    """The model file does not describe a valid DFA."""


class UnknownSymbolError(ValueError):
    """An input token is not a symbol of the alphabet."""


class RunResult:
    """The states visited while reading one input string, and the verdict."""

    def __init__(self, input_symbols, states_visited, accepted):
        self.input_symbols = input_symbols
        self.states_visited = states_visited  # starts with the start state
        self.accepted = accepted

    @property
    def final_state(self):
        return self.states_visited[-1]


class DFA:
    """M = (Q, Sigma, delta, q0, F), plus the labels, state meanings and Moore outputs."""

    def __init__(self, states, alphabet, transition_table, start_state, accepting_states,
                 state_labels, state_meanings, symbol_codes, state_outputs):
        self.states = list(states)
        self.alphabet = list(alphabet)
        self.transition_table = transition_table
        self.start_state = start_state
        self.accepting_states = set(accepting_states)
        self.state_labels = state_labels
        self.state_meanings = state_meanings
        self.symbol_codes = symbol_codes
        self.state_outputs = state_outputs
        self.check_is_valid_dfa()
        # A token in the input may be the full symbol name or its short code.
        self.symbol_for_token = {}
        for symbol in self.alphabet:
            self.symbol_for_token[symbol.lower()] = symbol
            self.symbol_for_token[self.symbol_codes[symbol].lower()] = symbol

