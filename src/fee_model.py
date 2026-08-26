"""
Kalshi taker fee calculator.

Per Kalshi's fee schedule (as of 2025):
  taker fee per contract = round_up(0.07 × C × P × (1 - P))
  where C = number of contracts, P = price (0–1 scale).

The round-up is applied per-contract in cents, per Kalshi's documentation.
A round-trip trade (enter + exit) pays taker fees twice.

Source: https://kalshi.com/help/fees
"""
import math


def taker_fee_per_contract(price: float) -> float:
    """
    Return the taker fee in dollars for a single contract at `price` (0–1 scale).
    Uses ceiling to nearest cent as Kalshi specifies.
    """
    if not 0.0 < price < 1.0:
        raise ValueError(f"price must be in (0, 1), got {price}")
    raw_cents = 0.07 * price * (1.0 - price) * 100  # in cents for 1 contract
    return math.ceil(raw_cents) / 100  # round up to cent, return as dollars


def round_trip_fee(price_enter: float, price_exit: float, contracts: int = 1) -> float:
    """
    Total taker fee (dollars) for entering at price_enter and exiting at price_exit.
    Both legs are taker orders.
    """
    fee_enter = taker_fee_per_contract(price_enter) * contracts
    fee_exit = taker_fee_per_contract(price_exit) * contracts
    return fee_enter + fee_exit


def net_pnl(
    price_enter: float,
    price_exit: float,
    contracts: int = 1,
    side: str = "yes",
) -> float:
    """
    Net P&L in dollars for a round-trip taker trade after fees.

    side='yes': buy YES at price_enter, sell YES at price_exit.
    side='no' : buy NO at price_enter (cost = 1-price_enter), sell NO at price_exit.

    A YES contract costs price_enter dollars and is worth $1 if settled YES.
    Selling before settlement: proceeds = price_exit per contract.
    """
    side = side.lower()
    if side == "yes":
        gross = (price_exit - price_enter) * contracts
    elif side == "no":
        # NO costs (1 - price_enter), sells at (1 - price_exit)
        gross = ((1 - price_exit) - (1 - price_enter)) * contracts
    else:
        raise ValueError("side must be 'yes' or 'no'")
    fees = round_trip_fee(price_enter, price_exit, contracts)
    return gross - fees


if __name__ == "__main__":
    # Quick sanity check
    for p in [0.1, 0.3, 0.5, 0.7, 0.9]:
        print(f"  P={p:.1f}  fee/contract=${taker_fee_per_contract(p):.4f}")
    print()
    print("Round-trip enter=0.30, exit=0.55, 10 contracts:")
    print(f"  net P&L = ${net_pnl(0.30, 0.55, 10, 'yes'):.4f}")
