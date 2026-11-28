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


def table_filling(automaton):
    """Run the table-filling algorithm and return a MinimizationResult."""
    reachable_states = automaton.reachable_states()
    unreachable_states = []
    for state in automaton.states:
        if state not in reachable_states:
            unreachable_states.append(state)
    all_pairs = list(combinations(reachable_states, 2))
    marked_pairs = {}

    # Round 0: an accepting state and a non-accepting state are separated by the empty string.
    for first_state, second_state in all_pairs:
        first_accepts = first_state in automaton.accepting_states
        second_accepts = second_state in automaton.accepting_states
        if first_accepts != second_accepts:
            marked_pairs[(first_state, second_state)] = (0, ())

    current_round = 0
    while True:
        current_round += 1
        newly_marked_pairs = {}
        for first_state, second_state in all_pairs:
            if (first_state, second_state) in marked_pairs:
                continue
            for input_symbol in automaton.alphabet:
                first_next_state = automaton.next_state(first_state, input_symbol)
                second_next_state = automaton.next_state(second_state, input_symbol)
                if first_next_state == second_next_state:
                    continue
                next_pair = order_pair(reachable_states, first_next_state, second_next_state)
                if next_pair in marked_pairs:
                    suffix_of_next_pair = marked_pairs[next_pair][1]
                    newly_marked_pairs[(first_state, second_state)] = (
                        current_round, (input_symbol,) + suffix_of_next_pair)
                    break
        if not newly_marked_pairs:
            break
        marked_pairs.update(newly_marked_pairs)

    equivalent_pairs = []
    for pair in all_pairs:
        if pair not in marked_pairs:
            equivalent_pairs.append(pair)

    # Group the states: a state joins the block of any state it is equivalent to.
    blocks = []
    for state in reachable_states:
        block_for_state = None
        for block in blocks:
            for other_state in block:
                if order_pair(reachable_states, state, other_state) in equivalent_pairs:
                    block_for_state = block
        if block_for_state is None:
            blocks.append([state])
        else:
            block_for_state.append(state)

    return MinimizationResult(automaton, reachable_states, unreachable_states, marked_pairs,
                              equivalent_pairs, blocks, current_round)
