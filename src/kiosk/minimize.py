"""DFA minimization by the table-filling (Myhill-Nerode) algorithm.

Round 0 marks every pair of states where exactly one state is accepting;
the empty suffix separates them. Each later round marks a pair when some
symbol sends it to a pair marked in an earlier round, and records that
symbol followed by the marked pair's suffix. Because a round only reads
marks from earlier rounds, every recorded suffix is a shortest one. Pairs
that are never marked are equivalent, and equivalent states are merged
into one block.
"""

from itertools import combinations


class MinimizationResult:
    """What table filling found: the marked pairs with their round and suffix, the equivalent pairs and the blocks."""

    def __init__(self, original_automaton, reachable_states, unreachable_states, marked_pairs,
                 equivalent_pairs, blocks, rounds):
        self.original_automaton = original_automaton
        self.reachable_states = reachable_states
        self.unreachable_states = unreachable_states
        self.marked_pairs = marked_pairs  # (first_state, second_state) -> (round_marked, distinguishing_suffix)
        self.equivalent_pairs = equivalent_pairs
        self.blocks = blocks
        self.rounds = rounds  # rounds that marked new pairs, counting round 0

    @property
    def states_before(self):
        return len(self.original_automaton.states)

    @property
    def states_after(self):
        return len(self.blocks)

    def mark_for_pair(self, first_state, second_state):
        """Return (round_marked, distinguishing_suffix) for a pair, or None if the pair is equivalent."""
        pair = order_pair(self.reachable_states, first_state, second_state)
        return self.marked_pairs.get(pair)


def order_pair(state_order, first_state, second_state):
    """Return the pair with the earlier state in the model order first."""
    if state_order.index(first_state) < state_order.index(second_state):
        return (first_state, second_state)
    return (second_state, first_state)


