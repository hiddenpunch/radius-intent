"""Arbitrage criteria v2: where did the profit come from. Definitions live in CRITERIA_v2.md."""
from fractions import Fraction

VERSION = "arbitrage-criteria-v2"
# Exploratory values, not calibrated on mentor-labelled examples.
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
        trade_interval_seconds=max(leg["time"] for leg in legs) - start,
        holding_seconds=max(leg["time"] for leg in legs) - start,  # legacy review DB alias
        bought_quantity=bought, sold_quantity=sold,
        residual_position_quantity=bought - sold,
        unmatched_buy_quantity=bought - matched,
        unmatched_sell_quantity=sold - matched,
        net_position_change_ratio=(bought - sold) / max(bought, sold),
        order="same_tx" if one_tx else first["side"] + "_first",
        split_fills=dict(buy=sum(leg["side"] == "buy" for leg in legs),
                         sell=sum(leg["side"] == "sell" for leg in legs)),
    )


def evaluate(metrics, *, gas_cost=None, evidence=None):
    """Evaluate a pre-linked, same-quote episode; never produce ground-truth labels.

    Evidence values must be True, False or None (not yet verified). Gas includes
    all transaction costs in the decomposition quote unit. Missing is not zero.
    A failed threshold does not establish ordinary trading or operator intent.
    """
    evidence = evidence or {}
    checks = {}

    def check(name, value, limit, operator):
        checks[name] = dict(value=value, threshold=limit, operator=operator,
                           passed=None if value is None else
                           value <= limit if operator == "<=" else
                           value >= limit if operator == ">=" else value > limit)

    interval = metrics.get("trade_interval_seconds", metrics.get("holding_seconds"))
    ratio = metrics.get("net_position_change_ratio")
    magnitude = None if ratio is None else abs(ratio)
    check("link_window", interval, THRESHOLDS["link_window_seconds"], "<=")
    check("quantity_tolerance", magnitude, THRESHOLDS["quantity_tolerance"], "<=")
    check("price_gap_share", metrics.get("price_gap_share"), THRESHOLDS["min_price_gap_share"], ">=")
    check("trade_interval", interval, THRESHOLDS["max_holding_seconds"], "<=")
    check("residual_position", magnitude, THRESHOLDS["max_net_position_change"], "<=")
    if gas_cost is not None and gas_cost < 0:
        raise ValueError("gas_cost must be nonnegative or None")
    gap, execution = metrics.get("price_gap_pnl"), metrics.get("execution_pnl")
    cost = None if gas_cost is None or execution is None else gas_cost - execution
    check("cost_coverage", gap if cost is not None else None, cost, ">")
    for key in evidence_keys():
        if key == "candidate_link" and key not in evidence:
            continue  # Optional for callers without a competing-candidate search.
        value = evidence.get(key)
        if value is not None and type(value) is not bool:
            raise ValueError(f"{key} must be True, False or None")
        checks[key] = dict(value=value, passed=value)
    numeric = [v["passed"] for k, v in checks.items() if k not in evidence_keys()]
    rule_status = ("not_met" if False in numeric else
                   "pending" if None in numeric else "met")
    evidence_complete = all(v["passed"] is True for k, v in checks.items() if k in evidence_keys())
    status = ("hold" if not evidence_complete or rule_status == "pending" else
              "arbitrage_candidate" if rule_status == "met" else "criteria_not_met")
    gross = metrics.get("gross_pnl")
    return dict(criteria_version=VERSION, threshold_status="exploratory",
                status=status, rule_status=rule_status, checks=checks,
                pending=[k for k, v in checks.items() if v["passed"] is None],
                failed=[k for k, v in checks.items() if v["passed"] is False],
                matched_net_pnl=None if gross is None or gas_cost is None else gross - gas_cost,
                ground_truth_label=None)


def evidence_keys():
    return ("same_subject", "same_asset", "opposite_sides_distinct_markets",
            "alternative_explanations_reviewed", "cash_flows_reconciled", "candidate_link")
