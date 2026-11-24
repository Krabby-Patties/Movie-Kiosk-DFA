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

    @classmethod
    def load(cls, model_file=DEFAULT_MODEL_FILE):
        """Read a model JSON file and return the DFA it describes."""
        with open(model_file, encoding="utf-8") as file:
            model = json.load(file, object_pairs_hook=reject_duplicate_keys)
        try:
            states = []
            state_labels = {}
            state_meanings = {}
            state_outputs = {}
            for state_entry in model["states"]:
                state_name = state_entry["name"]
                states.append(state_name)
                state_labels[state_name] = state_entry.get("label", state_name)
                state_meanings[state_name] = state_entry.get("meaning", "")
                state_outputs[state_name] = state_entry.get("output", "")
            alphabet = []
            symbol_codes = {}
            for symbol_entry in model["alphabet"]:
                symbol = symbol_entry["symbol"]
                alphabet.append(symbol)
                symbol_codes[symbol] = symbol_entry.get("code", symbol)
            return cls(states, alphabet, model["delta"], model["start"], model["accepting"],
                       state_labels, state_meanings, symbol_codes, state_outputs)
        except KeyError as error:
            raise ModelError(f"model file is missing field {error}") from error

    def check_is_valid_dfa(self):
        """Raise ModelError unless the table is a total, deterministic DFA."""
        if len(set(self.states)) != len(self.states) or len(set(self.alphabet)) != len(self.alphabet):
            raise ModelError("repeated state or symbol name")
        for symbol in self.alphabet:
            if symbol in EPSILON_SPELLINGS:
                raise ModelError(f"epsilon is not a DFA input symbol: {set([symbol])}")
        if self.start_state not in self.states:
            raise ModelError(f"start state {self.start_state!r} not in Q")
        for state in self.accepting_states:
            if state not in self.states:
                raise ModelError(f"accepting states {set(self.accepting_states) - set(self.states)} not in Q")
        if set(self.transition_table) != set(self.states):
            raise ModelError(
                f"delta rows {sorted(set(self.transition_table) ^ set(self.states))} do not match Q")
        for state in self.states:
            row = self.transition_table[state]
            for symbol in row:
                if symbol in EPSILON_SPELLINGS:
                    raise ModelError(f"epsilon move out of {state}: not allowed in a DFA")
                if symbol not in self.alphabet:
                    symbols_not_in_alphabet = sorted(set(row) - set(self.alphabet))
                    raise ModelError(f"row {state} uses symbols not in Sigma: {symbols_not_in_alphabet}")
            for symbol in self.alphabet:
                if symbol not in row:
                    missing_symbols = sorted(set(self.alphabet) - set(row))
                    raise ModelError(f"empty cell(s): delta({state}, {missing_symbols}) undefined")
                next_state = row[symbol]
                if not isinstance(next_state, str) or next_state not in self.states:
                    raise ModelError(f"delta({state}, {symbol}) = {next_state!r} is not a single state of Q")

    def split_into_symbols(self, input_text):
        """Split 'm s p t' or 'movie_selected, seats_chosen' into alphabet symbols."""
        if isinstance(input_text, str):
            tokens = re.split(r"[\s,]+", input_text.strip())
        else:
            tokens = list(input_text)
        tokens_without_blanks = []
        for token in tokens:
            if token:
                tokens_without_blanks.append(token)
        if tokens_without_blanks in (["ε"], ["eps"], ["epsilon"]):  # the empty string, written out
            return []
        symbols = []
        for position, token in enumerate(tokens_without_blanks, start=1):
            token_key = token.strip().lower()
            if token_key not in self.symbol_for_token:
                raise UnknownSymbolError(
                    f"'{token}' (token {position}) is not in the alphabet; "
                    f"valid symbols: {', '.join(self.alphabet)}")
            symbols.append(self.symbol_for_token[token_key])
        return symbols

    def next_state(self, current_state, input_symbol):
        """Return delta(current_state, input_symbol)."""
        return self.transition_table[current_state][input_symbol]

    def run(self, input_text):
        """Read one input string from the start state and return the states visited and the verdict."""
        input_symbols = self.split_into_symbols(input_text)
        states_visited = [self.start_state]
        current_state = self.start_state
        for input_symbol in input_symbols:
            current_state = self.next_state(current_state, input_symbol)
            states_visited.append(current_state)
        accepted = current_state in self.accepting_states
        return RunResult(tuple(input_symbols), tuple(states_visited), accepted)

    def accepts(self, input_text):
        """Return True if the input string ends in an accepting state."""
        return self.run(input_text).accepted

    def reachable_states(self):
        """Return the states that can be reached from the start state, in model order."""
        reached_states = [self.start_state]
        states_to_visit = [self.start_state]
        while states_to_visit:
            current_state = states_to_visit.pop(0)
            for input_symbol in self.alphabet:
                next_state = self.next_state(current_state, input_symbol)
                if next_state not in reached_states:
                    reached_states.append(next_state)
                    states_to_visit.append(next_state)
        states_in_model_order = []
        for state in self.states:
            if state in reached_states:
                states_in_model_order.append(state)
        return states_in_model_order

    def trap_states(self):
        """Return the non-accepting states that loop to themselves on every symbol."""
        traps = []
        for state in self.states:
            if state in self.accepting_states:
                continue
            loops_on_every_symbol = True
            for input_symbol in self.alphabet:
                if self.next_state(state, input_symbol) != state:
                    loops_on_every_symbol = False
            if loops_on_every_symbol:
                traps.append(state)
        return traps

    def format_trace(self, result):
        """Return a trace such as 'Idle --m--> Movie_Selected  REJECT'."""
        parts = [result.states_visited[0]]
        for input_symbol, state in zip(result.input_symbols, result.states_visited[1:]):
            parts.append(f"--{self.symbol_codes[input_symbol]}--> {state}")
        verdict = "ACCEPT" if result.accepted else "REJECT"
        return " ".join(parts) + "  " + verdict


def reject_duplicate_keys(key_value_pairs):
    """JSON hook: a repeated key would silently hide a second transition."""
    keys_seen = []
    for key, value in key_value_pairs:
        keys_seen.append(key)
    duplicate_keys = []
    for key in keys_seen:
        if keys_seen.count(key) > 1 and key not in duplicate_keys:
            duplicate_keys.append(key)
    if duplicate_keys:
        raise ModelError(f"duplicate key(s) {sorted(duplicate_keys)}: one transition per (state, symbol) only")
    return dict(key_value_pairs)
