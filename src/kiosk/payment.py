"""Payment methods and change-making.

All money is counted in whole cents. The credit is held here in Python, not
in the automaton: the DFA only ever sees the outcome, payment_made or
payment_failed. That keeps the set of states finite no matter how much
cash is inserted.
"""

from decimal import Decimal, InvalidOperation

# Denominations the cash slot accepts, in cents: $20, $10, $5, $1, quarters, dimes, nickels.
ACCEPTED_DENOMINATIONS_IN_CENTS = (2000, 1000, 500, 100, 25, 10, 5)
DECLINED_TEST_CARD_NUMBER = "4000000000000002"  # always declined by the simulated bank


def format_money(amount_in_cents):
    """Turn 1250 into '$12.50'."""
    return "$" + f"{amount_in_cents // 100}.{amount_in_cents % 100:02d}"


def parse_amount(text):
    """Turn '20' into 2000, '0.25' into 25 and '$5' into 500; raise ValueError if it is not an amount."""
    amount_text = text.strip().lstrip("$")
    try:
        amount_in_dollars = Decimal(amount_text)
    except InvalidOperation:
        raise ValueError(f"'{text}' is not an amount") from None
    if not amount_in_dollars.is_finite():
        raise ValueError(f"'{text}' is not an amount")
    amount_in_cents = amount_in_dollars * 100
    if amount_in_cents != amount_in_cents.to_integral_value() or amount_in_cents <= 0:
        raise ValueError(f"'{text}' is not a positive amount in whole cents")
    return int(amount_in_cents)


def make_change(change_in_cents, available_counts):
    """Return notes and coins worth exactly the change, or None if the inventory cannot make it.

    Tries the largest denomination first, and backs off to fewer of it when
    the rest cannot be made; plain greedy choice can fail when the inventory
    is short of some denomination.
    """
    denominations = []
    for denomination in sorted(available_counts, reverse=True):
        if available_counts[denomination] > 0:
            denominations.append(denomination)
    return find_change_from(denominations, 0, change_in_cents, available_counts)


def find_change_from(denominations, denomination_index, remaining_cents, available_counts):
    """Make the remaining change using denominations from denomination_index onward."""
    if remaining_cents == 0:
        return {}
    if denomination_index == len(denominations):
        return None
    denomination = denominations[denomination_index]
    most_that_fit = min(available_counts[denomination], remaining_cents // denomination)
    for count in range(most_that_fit, -1, -1):
        rest_of_change = find_change_from(
            denominations, denomination_index + 1, remaining_cents - count * denomination, available_counts)
        if rest_of_change is not None:
            change_plan = {}
            if count:
                change_plan[denomination] = count
            change_plan.update(rest_of_change)
            return change_plan
    return None


def card_number_passes_luhn_check(card_number):
    """Return True if the card number passes the Luhn checksum."""
    checksum_total = 0
    digits_from_right = card_number[::-1]
    for position, digit_character in enumerate(digits_from_right):
        digit = int(digit_character)
        if position % 2 == 1:
            digit = digit * 2
            if digit > 9:
                digit = digit - 9
        checksum_total += digit
    return checksum_total % 10 == 0


class PaymentResult:
    """The outcome of one payment attempt."""

    def __init__(self, succeeded, payment_method, amount_charged_in_cents=0, amount_tendered_in_cents=0,
                 change_in_cents=0, change_breakdown=None, message="", account=""):
        self.succeeded = succeeded
        self.payment_method = payment_method
        self.amount_charged_in_cents = amount_charged_in_cents  # the order total, if it succeeded
        self.amount_tendered_in_cents = amount_tendered_in_cents  # what the customer put in
        self.change_in_cents = change_in_cents
        self.change_breakdown = dict(change_breakdown or {})
        self.message = message
        self.account = account  # wallet id, used for refunds


class CashDrawer:
    """The cash slot plus the notes and coins available for change."""

    def __init__(self):
        self.change_inventory = {1000: 5, 500: 5, 100: 10, 25: 20, 10: 20, 5: 20}
        self.inserted_amounts_in_cents = []

    @property
    def amount_inserted_in_cents(self):
        return sum(self.inserted_amounts_in_cents)

    def insert(self, amount_in_cents):
        """Accept one note or coin, or raise ValueError if the denomination is not accepted."""
        if amount_in_cents not in ACCEPTED_DENOMINATIONS_IN_CENTS:
            accepted_text = ", ".join(format_money(denomination) for denomination in ACCEPTED_DENOMINATIONS_IN_CENTS)
            raise ValueError(f"{format_money(amount_in_cents)} is not accepted; use " + accepted_text)
        self.inserted_amounts_in_cents.append(amount_in_cents)

    def return_inserted_cash(self):
        """Give back everything inserted so far and return that amount."""
        returned_amount = self.amount_inserted_in_cents
        self.inserted_amounts_in_cents = []
        return returned_amount

    def settle(self, total_in_cents):
        """Keep the inserted cash and plan the change, or fail and return the cash."""
        amount_tendered = self.amount_inserted_in_cents
        if amount_tendered < total_in_cents:
            return PaymentResult(False, "cash", amount_tendered_in_cents=amount_tendered,
                                 message=f"only {format_money(amount_tendered)} inserted, "
                                         f"{format_money(total_in_cents)} due")
        change_in_cents = amount_tendered - total_in_cents
        cash_available_for_change = dict(self.change_inventory)
        for inserted_amount in self.inserted_amounts_in_cents:  # inserted money can be paid back out as change
            cash_available_for_change[inserted_amount] = cash_available_for_change.get(inserted_amount, 0) + 1
        change_plan = make_change(change_in_cents, cash_available_for_change)
        if change_plan is None:
            self.return_inserted_cash()
            return PaymentResult(False, "cash", amount_tendered_in_cents=amount_tendered,
                                 message=f"cannot make {format_money(change_in_cents)} change; "
                                         f"{format_money(amount_tendered)} returned")
        for denomination, count in change_plan.items():
            cash_available_for_change[denomination] -= count
        self.change_inventory = cash_available_for_change
        self.inserted_amounts_in_cents = []
        return PaymentResult(True, "cash", amount_charged_in_cents=total_in_cents,
                             amount_tendered_in_cents=amount_tendered, change_in_cents=change_in_cents,
                             change_breakdown=change_plan, message="cash accepted")


def charge_card(card_number, total_in_cents):
    """Charge the card, or return a failed result; raise ValueError if the number is malformed."""
    digits = card_number.replace(" ", "").replace("-", "")
    if not digits.isdigit() or not 13 <= len(digits) <= 19:
        raise ValueError("card number must be 13-19 digits")
    if not card_number_passes_luhn_check(digits):
        return PaymentResult(False, "card", message="card number failed the checksum; card rejected")
    if digits == DECLINED_TEST_CARD_NUMBER:
        return PaymentResult(False, "card", message="card declined by bank")
    return PaymentResult(True, "card", amount_charged_in_cents=total_in_cents,
                         amount_tendered_in_cents=total_in_cents,
                         message=f"card ending {digits[-4:]} approved", account=digits[-4:])


class EWallet:
    """Demo e-wallet accounts with balances in cents."""

    def __init__(self):
        self.balances_in_cents = {"alice@pay": 10000, "bob@pay": 500}

    def charge(self, wallet_id, total_in_cents):
        """Charge the wallet, or return a failed result; raise ValueError if no wallet id was entered."""
        wallet_id = wallet_id.strip().lower()
        if not wallet_id:
            raise ValueError("enter a wallet ID such as alice@pay")
        if wallet_id not in self.balances_in_cents:
            return PaymentResult(False, "e-wallet", message=f"wallet {wallet_id} not found")
        if self.balances_in_cents[wallet_id] < total_in_cents:
            return PaymentResult(False, "e-wallet",
                                 message=f"insufficient balance ({format_money(self.balances_in_cents[wallet_id])})")
        self.balances_in_cents[wallet_id] -= total_in_cents
        return PaymentResult(True, "e-wallet", amount_charged_in_cents=total_in_cents,
                             amount_tendered_in_cents=total_in_cents,
                             message=f"{wallet_id} charged {format_money(total_in_cents)}", account=wallet_id)

    def refund(self, wallet_id, amount_in_cents):
        """Put a refunded amount back into the wallet."""
        self.balances_in_cents[wallet_id] = self.balances_in_cents.get(wallet_id, 0) + amount_in_cents
