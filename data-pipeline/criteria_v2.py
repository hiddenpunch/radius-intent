"""Arbitrage criteria v2: where did the profit come from. Definitions live in CRITERIA_v2.md."""
from fractions import Fraction

VERSION = "arbitrage-criteria-v2"
# Initial values; tuned on mentor-labelled examples (see CRITERIA_v2.md section 4).
THRESHOLDS = dict(
    min_price_gap_share=Fraction(7, 10),
    max_holding_seconds=300,
    max_net_position_change=Fraction(3, 100),
    link_window_seconds=300,
    quantity_tolerance=Fraction(1, 10),
)


def decompose(legs, price):
    """Split matched-quantity PnL into price-gap, time and execution components.

    legs: dicts with tx_hash, market, side ('buy'|'sell'), quantity and value (quote paid or
    received, after swap fees) as Fractions, and time (unix seconds).
    price(market, t, side): executable marginal price before time t after LP fees
    (ask for a buy, bid for a sell), in the same quote unit as value.
    The three components sum exactly to the matched gross PnL; gas is separate.
    """
    if not legs or any(leg["side"] not in ("buy", "sell") or leg["quantity"] <= 0 for leg in legs):
        raise ValueError("Legs need a side and a positive quantity")
    bought = sum(leg["quantity"] for leg in legs if leg["side"] == "buy")
    sold = sum(leg["quantity"] for leg in legs if leg["side"] == "sell")
    if not bought or not sold:
        raise ValueError("An episode needs both a buy and a sell")
    matched = min(bought, sold)
    start = min(leg["time"] for leg in legs)
    gap = time = execution = Fraction(0)
    for leg in legs:
        # Only the matched quantity is decomposed; the remainder is a position change.
        scale = matched / (bought if leg["side"] == "buy" else sold)
        sign = 1 if leg["side"] == "sell" else -1
        quantity, value = leg["quantity"] * scale, leg["value"] * scale
        at_start = price(leg["market"], start, leg["side"])
        at_trade = price(leg["market"], leg["time"], leg["side"])
        gap += sign * quantity * at_start
        time += sign * quantity * (at_trade - at_start)
        execution += sign * (value - quantity * at_trade)
    first = min(legs, key=lambda leg: leg["time"])
    one_tx = len({leg.get("tx_hash") for leg in legs}) == 1 and legs[0].get("tx_hash")
    swing = abs(gap) + abs(time)
    return dict(
        matched_quantity=matched, price_gap_pnl=gap, time_pnl=time, execution_pnl=execution,
        gross_pnl=gap + time + execution,
        price_gap_share=max(gap, Fraction(0)) / swing if swing else None,
        holding_seconds=max(leg["time"] for leg in legs) - start,
        net_position_change_ratio=(bought - sold) / max(bought, sold),
        order="same_tx" if one_tx else first["side"] + "_first",
        split_fills=dict(buy=sum(leg["side"] == "buy" for leg in legs),
                         sell=sum(leg["side"] == "sell" for leg in legs)),
    )
