"""Hold ranker: order the verifier's hold transactions for review. The model is not a judge.

Weak labels come from a verifier run on the random 300 addresses (radius-data/direct_evidence/random300{,_v2}):
arbitrage_validated = 1, not_arbitrage = 0, hold = no label (scored, never trained on). liquidation / lp_redemption
would be left out of training (there are none in these runs). Features are model_compare's 36 raw receipt features
(model_compare.receipt_features; no verifier status, gate or reason is a feature).

Experiment 1 (back-test): train on v1 only, score v1's holds, and measure how far forward the holds that v2 later
validated sit (precision@N, recall@N, lift over random order, average precision; exact hypergeometric p for the top N,
permutation p for average precision, sender-group bootstrap intervals). Repeated on two address-controlled subsets:
holds whose sender had no v1-validated transaction, and holds whose sender/contract group (model_compare.operator_groups)
had none.
Experiment 2 (no rule change): train on v2, rank v2's holds, write the ranking and what the top 100 have in common.
Experiment 3: experiment 1 with operator-graph features added (group size, v1-validated transactions of the other
addresses in the group, and separately the sender's own v1-validated count, leave-one-out on training rows). Group
membership comes from operator_graph's confirmed clusters (radius-data/operator/graph.json, built without any verifier
status) or from the receipts' sender/contract components; every validated count is recomputed from v1.

Inputs (radius-data/, outside the repository; read only):
  direct_evidence/random300/results.json, direct_evidence/random300_v2/results.json, operator/graph.json
  receipts: answer_set/raw, direct_evidence/cache (direct_evidence.Source, offline only; no network request is made)
Outputs: <data>/model/hold_ranker.json (all results), <data>/model/hold_ranking_v2.json (experiment 2 ranking; full
hashes, stays outside the repository) and data-pipeline/reports/HOLD_RANKER.md (masked report).

Usage: python3 data-pipeline/hold_ranker.py --offline [--data <radius-data>] [--out <radius-data>/model]
       [--report data-pipeline/reports/HOLD_RANKER.md | -]
"""
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path

from direct_evidence import PUBLIC_ROUTERS, Source, topic
from evaluate_answer_set import mask_addr, sha256_file
from model_compare import CACHES, FEATURE_NAMES, FEATURES, LOGIT_PARAMS, gbdt, logit, matrix, operator_groups, \
    receipt_features, slog
from operator_graph import PUBLIC, find_data
from screen_scoring import ENTRYPOINTS

ROOT = Path(__file__).resolve().parent.parent
VERSION = "hold-ranker-v1"
SEED = 0
SEEDS = (0, 1, 2, 3, 4)  # seed 0 is reported; the others only show whether the GBDT moves with the seed
TOP_N = (50, 100, 200, 436, 1000)
BOOTSTRAP = 1000
PERMUTATIONS = 1000
POSITIVE, NEGATIVE, HOLD = "arbitrage_validated", "not_arbitrage", "hold"
UNLABELLED = ("liquidation", "lp_redemption")  # neither 1 nor 0: left out of training
RUNS = {"v1": "direct_evidence/random300/results.json", "v2": "direct_evidence/random300_v2/results.json"}
GRAPH = "operator/graph.json"
# Counts written in DIRECT_EVIDENCE.md ("결과: v1 → v2"); the run is checked against them.
EXPECTED = {"transactions": 13251, "v1_validated": 72, "v1_hold": 5084, "v1_not_arbitrage": 8095,
            "v2_validated": 521, "v2_hold": 4633, "v2_not_arbitrage": 8097, "v1_validated_to_v2_validated": 72,
            "v1_hold_to_v2_validated": 436, "v1_not_arbitrage_to_v2_validated": 13}
GRAPH_FEATURES = {
    "g_group_size": "보낸 주소가 속한 묶음의 주소 수 (묶음 밖이면 1)",
    "g_others_validated": "같은 묶음의 다른 송신 주소가 학습 시점 버전에서 검증 통과한 거래 수",
    "g_others_any": "같은 묶음의 다른 송신 주소에 학습 시점 검증 통과가 있나",
}
SELF_FEATURE = {"g_self_validated": "보낸 주소 자신의 학습 시점 검증 통과 거래 수 (학습 행은 자기 자신 제외)"}
GROUP_SOURCES = {"cluster": "운영 주체 그래프의 확인 묶음 (operator/graph.json clusters)",
                 "call": "영수증의 송신자·호출 컨트랙트 연결 요소 (model_compare.operator_groups)"}
EVAL_SETS = {"all": "v1 보류 전체",
             "sender_control": "주소 누수 통제: 학습(v1)에 검증 통과 거래가 있던 송신 주소의 보류를 뺌",
             "group_control": "묶음 누수 통제: 학습(v1)에 검증 통과 거래가 있던 송신자·호출 컨트랙트 묶음의 보류를 뺌"}
MODELS = {"gbdt": "LightGBM", "logit": "로지스틱 회귀"}
BASELINES = {"best_feature": "단일 특징 정렬 (v1 학습 행에서 라벨을 가장 잘 가르는 특징 하나로 줄 세움)",
             "v1_reason": "v1 보류 사유 정렬 (`undecoded_swaps_or_events` 가 없는 보류를 먼저, 그 안은 해시 순)"}
UNDECODED = "undecoded_swaps_or_events"
# Event signatures named in the experiment 2 summary (topic0, first 10 characters).
KNOWN_TOPICS = {topic(sig)[:10]: name for sig, name in (
    ("Transfer(address,address,address,uint256,uint256)", "ERC-6909 Transfer"),
    ("TransferSingle(address,address,address,uint256,uint256)", "ERC-1155 TransferSingle"),
    ("TransferBatch(address,address,address,uint256[],uint256[])", "ERC-1155 TransferBatch"))}
VERIFIER_WORDS = ("status", "gate", "reason", "validated", "verdict", "hold", "label")


# ------------------------------------------------------------------ weak labels and ranking (pure, tested offline)

def weak_labels(statuses):
    """Training rows of one verifier run. Returns (train indices, y, hold indices, counts)."""
    train, y, hold = [], [], []
    for i, s in enumerate(statuses):
        if s == POSITIVE:
            train.append(i), y.append(1)
        elif s == NEGATIVE:
            train.append(i), y.append(0)
        elif s == HOLD:
            hold.append(i)
    counts = dict(Counter(statuses))
    return train, y, hold, {"positive": sum(y), "negative": len(y) - sum(y), "hold": len(hold),
                            "left_out": {s: counts.get(s, 0) for s in UNLABELLED}}


def rank_order(scores, keys):
    """Indices from the highest score down; equal scores fall back to the key (tx hash), so the order is stable."""
    return sorted(range(len(scores)), key=lambda i: (-scores[i], keys[i]))


def average_precision(rel):
    """Average precision of a ranked 0/1 list (mean precision at each positive). None without positives."""
    hits, total = 0, 0.0
    for k, r in enumerate(rel, 1):
        if r:
            hits += 1
            total += hits / k
    return total / hits if hits else None


def hypergeom_tail(k, n, positives, draw):
    """P(X >= k) when `draw` of n items are picked at random and `positives` of the n are positive (exact)."""
    hi = min(draw, positives)
    num = sum(math.comb(positives, i) * math.comb(n - positives, draw - i) for i in range(max(k, 0), hi + 1))
    return num / math.comb(n, draw)


def top_n(rel, ns=TOP_N):
    """precision@N, recall@N, what a random pick of N would give, lift and the exact one-sided p for each N.
    rel: 0/1 in ranked order. N larger than the list is cut to its length (`n_used`)."""
    n, pos = len(rel), sum(rel)
    out = []
    cum = [0]
    for r in rel:
        cum.append(cum[-1] + r)
    for N in ns:
        m = min(N, n)
        k = cum[m]
        base = pos / n if n else None
        prec = k / m if m else None
        out.append({"n": N, "n_used": m, "hits": k, "precision": _r(prec), "recall": _r(k / pos) if pos else None,
                    "random_precision": _r(base), "random_hits": _r(m * base) if base is not None else None,
                    "lift": _r(prec / base) if base else None,
                    "p_value": _r(hypergeom_tail(k, n, pos, m), 12) if m else None})
    return out


def tie_blocks(sorted_scores, ns=TOP_N):
    """For each cut-off N: how many rows share the score at position N, and how many of those are inside the top N
    (when the block crosses the cut-off, which tied rows count depends on the hash order)."""
    out = {}
    for N in ns:
        if N > len(sorted_scores) or N == 0:
            continue
        s = sorted_scores[N - 1]
        block = [i for i, x in enumerate(sorted_scores) if x == s]
        out[N] = {"size": len(block), "inside": sum(i < N for i in block)}
    return out


def exclude_seen(eval_idx, keys, seen):
    """Evaluation rows whose key (sender or group) is not in `seen` (the keys that had a positive in training)."""
    return [i for i in eval_idx if keys[i] not in seen]


def graph_features(senders, train_status, group_of, group_size, with_self=False):
    """Operator-graph features per row from the training-time statuses only.
    senders: sender per row; train_status: status per row in the training-time verifier run (never a later run);
    group_of: sender -> group key (a sender outside any group is its own group); group_size: group key -> addresses.
    The own-count feature leaves the row itself out, so a training positive does not see its own label."""
    val = Counter(s for s, st in zip(senders, train_status) if st == POSITIVE)
    by_group = Counter()
    for s, c in val.items():
        by_group[group_of.get(s, s)] += c
    out = []
    for s, st in zip(senders, train_status):
        g = group_of.get(s, s)
        others = by_group[g] - val[s]
        row = {"g_group_size": group_size.get(g, 1), "g_others_validated": others, "g_others_any": int(others > 0)}
        if with_self:
            row["g_self_validated"] = val[s] - (st == POSITIVE)
        out.append(row)
    return out


def row_graph_features(rows, version, groups, with_self=False):
    """graph_features for rows (dicts with sender and one status per verifier version) using only `version`'s status."""
    gof, size = groups
    return graph_features([r["sender"] for r in rows], [r[version] for r in rows], gof, size, with_self)


def call_groups(rows):
    """sender -> component key and key -> number of addresses (senders + non-public called contracts), from the
    receipts' (sender, to) pairs. No verifier status is read."""
    pairs = [(r["sender"], r["to"]) for r in rows]
    gid = operator_groups(pairs)
    members = defaultdict(set)
    group_of = {}
    for (s, to), g in zip(pairs, gid):
        group_of[s] = g
        members[g].add(s)
        if to and to not in PUBLIC_ROUTERS and to not in ENTRYPOINTS:
            members[g].add(to)
    return group_of, {g: len(m) for g, m in members.items()}


def cluster_groups(clusters):
    """sender -> cluster id and id -> member count from operator_graph clusters (members include contracts)."""
    group_of, size = {}, {}
    for c in clusters:
        size[c["id"]] = len(c["members"])
        for m in c["members"]:
            group_of[m] = c["id"]
    return group_of, size


def _r(x, digits=4):
    return None if x is None else round(float(x), digits)


# ------------------------------------------------------------------ uncertainty (numpy)

def _ap_np(rel):
    import numpy as np
    pos = rel.sum()
    if not pos:
        return float("nan")
    hits = np.cumsum(rel)
    return float((hits / np.arange(1, len(rel) + 1) * rel).sum() / pos)


def permutation_ap(rel, reps=PERMUTATIONS, seed=SEED):
    """Average precision of random orders of the same rows: mean, and the p of seeing the observed AP or more."""
    import numpy as np
    rel = np.asarray(rel, dtype=float)
    obs = _ap_np(rel)
    rng = np.random.default_rng(seed)
    draws = np.array([_ap_np(rel[rng.permutation(len(rel))]) for _ in range(reps)])
    return {"random_mean": _r(draws.mean()), "random_95": [_r(x) for x in np.percentile(draws, [2.5, 97.5])],
            "p_value": _r((1 + int((draws >= obs - 1e-12).sum())) / (1 + reps), 6), "reps": reps}


def bootstrap(truth, groups, positions, ns=TOP_N, reps=BOOTSTRAP, seed=SEED, pairs=()):
    """Sender-group bootstrap of the evaluation rows (the fitted scores stay fixed).
    positions: method -> rank position of each row (lower = earlier). Returns 95% percentile intervals per method
    of AP, AP minus the resample's positive share, precision@N and lift@N; and for each (a, b) in pairs the interval
    of a - b on the same resamples."""
    import numpy as np
    truth = np.asarray(truth, dtype=float)
    pos = {m: np.asarray(p) for m, p in positions.items()}
    by = defaultdict(list)
    for i, g in enumerate(groups):
        by[g].append(i)
    keys = sorted(by)
    members = [np.array(by[k]) for k in keys]
    rng = np.random.default_rng(seed)
    names = ["ap", "ap_minus_base"] + [f"precision@{n}" for n in ns] + [f"lift@{n}" for n in ns]
    draws = {m: {k: [] for k in names} for m in pos}
    empty = 0
    for _ in range(reps):
        idx = np.concatenate([members[j] for j in rng.integers(0, len(keys), len(keys))])
        t = truth[idx]
        base = t.mean()
        if not t.sum():
            empty += 1
            continue
        for m, p in pos.items():
            rel = t[np.argsort(p[idx], kind="stable")]
            ap = _ap_np(rel)
            draws[m]["ap"].append(ap)
            draws[m]["ap_minus_base"].append(ap - base)
            for n in ns:
                prec = rel[:n].mean()
                draws[m][f"precision@{n}"].append(prec)
                draws[m][f"lift@{n}"].append(prec / base)
    ci = lambda xs: [_r(x) for x in np.percentile(xs, [2.5, 97.5])] if xs else None
    out = {m: {k: ci(v) for k, v in d.items()} for m, d in draws.items()}
    diffs = {}
    for a, b in pairs:
        diffs[f"{a}-{b}"] = {k: ci([x - y for x, y in zip(draws[a][k], draws[b][k])]) for k in names}
    return {"intervals": out, "differences": diffs, "reps": reps, "skipped_no_positive": empty,
            "groups": len(keys), "unit": "sender"}


# ------------------------------------------------------------------ data

def load_rows(data):
    """One row per random-300 transaction with v1 and v2 status (same transaction set in both runs)."""
    runs = {v: json.loads((Path(data) / p).read_text(encoding="utf-8"))["episodes"] for v, p in RUNS.items()}
    v2 = {e["tx_hash"].lower(): e for e in runs["v2"]}
    rows = []
    for e in runs["v1"]:
        h = e["tx_hash"].lower()
        f = v2.get(h)
        rows.append(dict(tx_hash=h, sender=e["eoa"].lower(), v1=e["status"], v2=f["status"] if f else None,
                         v1_reasons=list(e.get("reasons", [])), v2_reasons=list(f.get("reasons", [])) if f else [],
                         v2_detail=hold_detail(f) if f and f["status"] == HOLD else None))
    rows.sort(key=lambda r: r["tx_hash"])
    return rows, {v: len(e) for v, e in runs.items()}, len(set(v2) - {r["tx_hash"] for r in rows})


def hold_detail(e):
    """What a v2 hold shows in the verifier output (used only to describe the ranking, never as a feature)."""
    ev = e.get("events", {})
    return {"swap_kinds": sorted({s.get("kind") for s in (e.get("swaps") or []) + (e.get("vault_swaps") or [])
                                  if s.get("kind")}),
            "decode_errors": sorted({x.get("kind", "?") for x in e.get("swap_decode_errors") or []}),
            "unidentified_emitters": sorted({u["emitter"] for u in ev.get("unidentified", [])}),
            "unidentified_topics": sorted({(u.get("topic0") or "(topic 없음)")[:10] for u in ev.get("unidentified", [])}),
            "event_kinds": sorted(k for k in ("flash", "liquidation", "liquidity", "lending_or_reward",
                                              "non_erc20_transfer") if ev.get(k)),
            "contract": (e.get("contract") or "").lower()}


def load_receipts(data, hashes):
    """Receipts from the raw caches, offline. Returns (found, missing hashes)."""
    sources = [Source(Path(data) / c, offline=True) for c in CACHES]
    found, missing = {}, []
    for h in hashes:
        for s in sources:
            try:
                found[h] = s.call("eth_getTransactionReceipt", [h])
                break
            except RuntimeError:
                continue
        else:
            missing.append(h)
    return found, missing


def count_check(rows, n_files):
    s1, s2 = Counter(r["v1"] for r in rows), Counter(r["v2"] for r in rows)
    move = Counter((r["v1"], r["v2"]) for r in rows)
    read = {"transactions": len(rows), "v1_validated": s1[POSITIVE], "v1_hold": s1[HOLD],
            "v1_not_arbitrage": s1[NEGATIVE], "v2_validated": s2[POSITIVE], "v2_hold": s2[HOLD],
            "v2_not_arbitrage": s2[NEGATIVE], "v1_validated_to_v2_validated": move[(POSITIVE, POSITIVE)],
            "v1_hold_to_v2_validated": move[(HOLD, POSITIVE)],
            "v1_not_arbitrage_to_v2_validated": move[(NEGATIVE, POSITIVE)]}
    return {"expected": EXPECTED, "read": read, "match": {k: read[k] == v for k, v in EXPECTED.items()},
            "file_episodes": n_files, "v1_statuses": dict(s1), "v2_statuses": dict(s2),
            "transitions": {f"{a}->{b}": n for (a, b), n in sorted(move.items())}}


# ------------------------------------------------------------------ models and evaluation

def fit_scores(X_train, y, X_eval, method, seed=SEED, make_gbdt=None):
    import numpy as np
    model = (make_gbdt or gbdt()[1])(seed) if method == "gbdt" else logit(seed)
    model.fit(np.asarray(X_train), np.asarray(y))
    return [float(p) for p in model.predict_proba(np.asarray(X_eval))[:, 1]]


def evaluate(scores, keys, truth, groups, subsets, ns=TOP_N, seed=SEED):
    """scores/keys/truth/groups: per evaluation row of the full set. subsets: name -> row indices (into those lists).
    Ranks inside each subset and returns the metrics plus a bootstrap over that subset."""
    out = {}
    for name, idx in subsets.items():
        sc = [scores[i] for i in idx]
        order = rank_order(sc, [keys[i] for i in idx])
        rel = [int(truth[idx[j]]) for j in order]
        n, pos = len(rel), sum(rel)
        ap = average_precision(rel)
        position = [0] * n
        for p, j in enumerate(order):
            position[j] = p
        boot = bootstrap([truth[i] for i in idx], [groups[i] for i in idx], {"m": position}, ns, seed=seed) \
            if pos else None
        out[name] = {"n": n, "positives": pos, "senders": len({groups[i] for i in idx}),
                     "positive_senders": len({groups[i] for i in idx if truth[i]}),
                     "random_precision": _r(pos / n) if n else None, "top_n": top_n(rel, ns),
                     "ap": _r(ap), "ap_random_baseline": _r(pos / n) if n else None,
                     "ap_permutation": permutation_ap(rel, seed=seed) if pos else None,
                     "bootstrap": boot["intervals"]["m"] if boot else None,
                     "bootstrap_skipped": boot["skipped_no_positive"] if boot else None,
                     "ties": tie_blocks(sorted((sc[j] for j in order), reverse=True), ns),
                     "distinct_scores": len(set(sc))}
    return out


def compare_pair(scores_a, scores_b, keys, truth, groups, subsets, ns=TOP_N, seed=SEED):
    """Paired bootstrap of b - a (e.g. 36 + graph minus 36 only) on the same sender resamples."""
    out = {}
    for name, idx in subsets.items():
        pos_of = {}
        for m, sc in (("a", scores_a), ("b", scores_b)):
            order = rank_order([sc[i] for i in idx], [keys[i] for i in idx])
            p = [0] * len(idx)
            for r, j in enumerate(order):
                p[j] = r
            pos_of[m] = p
        if not any(truth[i] for i in idx):
            out[name] = None
            continue
        b = bootstrap([truth[i] for i in idx], [groups[i] for i in idx], pos_of, ns, seed=seed, pairs=(("b", "a"),))
        out[name] = b["differences"]["b-a"]
    return out


def single_feature_auc(X, y, names):
    """AUC of each feature alone against the weak label (a feature near 0 or 1 would be a copy of the label)."""
    from sklearn.metrics import roc_auc_score
    import numpy as np
    X = np.asarray(X)
    return {n: _r(roc_auc_score(y, X[:, j])) for j, n in enumerate(names)}


def leakage_check(feats_train1, y1, feats_train2, y2, X1, X2):
    import inspect
    banned = [n for n in FEATURE_NAMES if any(w in n for w in VERIFIER_WORDS)]
    params = list(inspect.signature(receipt_features).parameters)
    auc1 = single_feature_auc(X1, y1, FEATURE_NAMES)
    auc2 = single_feature_auc(X2, y2, FEATURE_NAMES)
    extreme = lambda auc: sorted(((n, a) for n, a in auc.items()), key=lambda x: -abs(x[1] - 0.5))[:6]
    return {"feature_function_parameters": params, "feature_names_with_verifier_words": banned,
            "single_feature_auc_v1": auc1, "single_feature_auc_v2": auc2,
            "most_separating_v1": extreme(auc1), "most_separating_v2": extreme(auc2),
            "any_auc_above_0_99": [n for n, a in {**auc1, **auc2}.items() if a >= 0.99 or a <= 0.01],
            "balancer_v3_rows_train_v1": sum(f["n_balancer_v3_swaps"] > 0 for f in feats_train1),
            "balancer_v3_rows_train_v2": sum(f["n_balancer_v3_swaps"] > 0 for f in feats_train2)}


# ------------------------------------------------------------------ experiments

def experiment1(rows, feats, make_gbdt, seed=SEED):
    statuses = [r["v1"] for r in rows]
    train, y, hold, counts = weak_labels(statuses)
    X = matrix(feats)
    Xtr, Xev = [X[i] for i in train], [X[i] for i in hold]
    keys = [rows[i]["tx_hash"] for i in hold]
    truth = [rows[i]["v2"] == POSITIVE for i in hold]
    senders = [rows[i]["sender"] for i in hold]
    subsets, info = control_subsets(rows, hold)
    scores = {m: fit_scores(Xtr, y, Xev, m, seed, make_gbdt) for m in MODELS}
    results = {m: evaluate(scores[m], keys, truth, senders, subsets) for m in MODELS}
    # Reference orders without a model: the single feature that best splits the v1 training labels (chosen on
    # training rows only), and v1's own hold reason (holds whose swaps and events were all read come first).
    auc = single_feature_auc(Xtr, y, FEATURE_NAMES)
    best = max(FEATURE_NAMES, key=lambda n: abs(auc[n] - 0.5))
    j, sign = FEATURE_NAMES.index(best), (1 if auc[best] >= 0.5 else -1)
    base_scores = {"best_feature": [sign * X[i][j] for i in hold],
                   "v1_reason": [0.0 if UNDECODED in rows[i]["v1_reasons"] else 1.0 for i in hold]}
    baselines = {k: evaluate(v, keys, truth, senders, subsets) for k, v in base_scores.items()}
    reason_split = Counter((UNDECODED in rows[i]["v1_reasons"], t) for i, t in zip(hold, truth))
    vs_baseline = {f"{m}-{k}": compare_pair(base_scores[k], scores[m], keys, truth, senders, subsets)
                   for m in MODELS for k in BASELINES}
    seed_ap = []
    for s in SEEDS:
        sc = fit_scores(Xtr, y, Xev, "gbdt", s, make_gbdt)
        rel = [int(truth[j]) for j in rank_order(sc, keys)]
        seed_ap.append(_r(average_precision(rel)))
    v1_neg_to_v2 = sum(1 for r in rows if r["v1"] == NEGATIVE and r["v2"] == POSITIVE)
    return {"train": counts, "wrong_weak_labels": v1_neg_to_v2, "eval_sets": info, "results": results,
            "baselines": baselines, "model_minus_baseline": vs_baseline, "best_feature": {"name": best, "train_auc": auc[best], "sign": sign},
            "v1_reason_split": {"decoded": {"n": reason_split[(False, True)] + reason_split[(False, False)],
                                            "v2_validated": reason_split[(False, True)]},
                                "undecoded": {"n": reason_split[(True, True)] + reason_split[(True, False)],
                                              "v2_validated": reason_split[(True, True)]}},
            "gbdt_seed_ap_all": dict(zip(map(str, SEEDS), seed_ap)), "concentration": concentration(rows, hold)}, \
        dict(train=train, y=y, hold=hold, keys=keys, truth=truth, senders=senders, subsets=subsets, scores=scores)


def control_subsets(rows, hold):
    """Evaluation subsets of the hold rows (indices into the hold list) and what each removes."""
    senders = [rows[i]["sender"] for i in hold]
    seen_s = {r["sender"] for r in rows if r["v1"] == POSITIVE}
    gof, _ = call_groups(rows)
    seen_g = {gof[r["sender"]] for r in rows if r["v1"] == POSITIVE}
    local = list(range(len(hold)))
    subsets = {"all": local, "sender_control": exclude_seen(local, senders, seen_s),
               "group_control": exclude_seen(local, [gof[s] for s in senders], seen_g)}
    info = {k: {"text": EVAL_SETS[k], "n": len(v)} for k, v in subsets.items()}
    info["sender_control"]["removed_senders"] = len(seen_s)
    info["group_control"]["removed_groups"] = len(seen_g)
    return subsets, info


def concentration(rows, hold):
    """How concentrated the back-test positives are by sender (address memorisation risk)."""
    seen = {r["sender"] for r in rows if r["v1"] == POSITIVE}
    pos = [rows[i] for i in hold if rows[i]["v2"] == POSITIVE]
    by = Counter(r["sender"] for r in pos)
    return {"v1_validated_senders": len(seen), "v1_hold_to_v2_validated": len(pos),
            "their_senders": len(by), "from_senders_with_v1_validated": sum(r["sender"] in seen for r in pos),
            "top_senders": [[mask_addr(a), n, a in seen] for a, n in sorted(by.items(), key=lambda x: (-x[1], x[0]))[:10]]}


def experiment3(rows, feats, clusters, e1, make_gbdt, seed=SEED):
    """36 features vs 36 + graph features, trained on v1, on experiment 1's evaluation subsets."""
    X = matrix(feats)
    senders_all = [r["sender"] for r in rows]
    sources = {"cluster": cluster_groups(clusters), "call": call_groups(rows)}
    out = {"variants": {}, "group_sources": GROUP_SOURCES}
    stats = {}
    for src, (gof, size) in sources.items():
        per_group = Counter(gof.get(s, s) for s in set(senders_all))
        stats[src] = {"senders_in_group": sum(n for n in per_group.values() if n >= 2),
                      "groups_with_2plus_senders": sum(1 for n in per_group.values() if n >= 2)}
        for with_self in (False, True):
            name = f"{src}{'_self' if with_self else ''}"
            gf = row_graph_features(rows, "v1", (gof, size), with_self)  # training-time run only, never v2
            gnames = list(GRAPH_FEATURES) + (list(SELF_FEATURE) if with_self else [])
            Xg = [x + [slog(float(g[n])) for n in gnames] for x, g in zip(X, gf)]
            Xtr, Xev = [Xg[i] for i in e1["train"]], [Xg[i] for i in e1["hold"]]
            block = {"features": gnames, "results": {}, "difference_vs_36": {}}
            for m in MODELS:
                sc = fit_scores(Xtr, e1["y"], Xev, m, seed, make_gbdt)
                block["results"][m] = evaluate(sc, e1["keys"], e1["truth"], e1["senders"], e1["subsets"])
                block["difference_vs_36"][m] = compare_pair(e1["scores"][m], sc, e1["keys"], e1["truth"],
                                                            e1["senders"], e1["subsets"])
            hold_gf = [gf[i] for i in e1["hold"]]
            block["eval_rows_with_others_validated"] = sum(g["g_others_any"] for g in hold_gf)
            if with_self:
                block["eval_rows_with_self_validated"] = sum(g["g_self_validated"] > 0 for g in hold_gf)
            out["variants"][name] = block
    out["group_stats"] = stats
    return out


def experiment2(rows, feats, make_gbdt, seed=SEED):
    statuses = [r["v2"] for r in rows]
    train, y, hold, counts = weak_labels(statuses)
    X = matrix(feats)
    Xtr, Xev = [X[i] for i in train], [X[i] for i in hold]
    keys = [rows[i]["tx_hash"] for i in hold]
    scores = {m: fit_scores(Xtr, y, Xev, m, seed, make_gbdt) for m in MODELS}
    order = rank_order(scores["gbdt"], keys)
    lorder = rank_order(scores["logit"], keys)
    lrank = {j: p + 1 for p, j in enumerate(lorder)}
    ranking = []
    for p, j in enumerate(order, 1):
        r = rows[hold[j]]
        ranking.append({"rank": p, "tx_hash": r["tx_hash"], "sender": r["sender"], "to": r["to"],
                        "score": _r(scores["gbdt"][j], 8), "logit_score": _r(scores["logit"][j], 8),
                        "logit_rank": lrank[j], "hold_reasons": r["v2_reasons"], **r["v2_detail"]})
    ranked_rows = [rows[hold[j]] for j in order]
    logit_rows = [rows[hold[j]] for j in lorder]
    summary = {"train": counts, "top_100": describe(ranked_rows[:100], ranked_rows),
               "logit_top_100": describe(logit_rows[:100], ranked_rows),
               "top_100_overlap_gbdt_logit": len({r["tx_hash"] for r in ranked_rows[:100]}
                                                 & {r["tx_hash"] for r in logit_rows[:100]}),
               "ties_gbdt": tie_blocks(sorted(scores["gbdt"], reverse=True), (50, 100, 200)),
               "distinct_scores_gbdt": len(set(scores["gbdt"]))}
    return summary, ranking


def show_address(a):
    return f"{mask_addr(a)} ({PUBLIC[a]})" if a in PUBLIC else mask_addr(a)


DESCRIBE = {  # key -> (values per row, display); counted on full values so look-alike masked addresses never merge
    "reasons": (lambda r: set(r["v2_reasons"]), str),
    "swap_kinds": (lambda r: r["v2_detail"]["swap_kinds"] or ["(해석된 스왑 없음)"], str),
    "decode_errors": (lambda r: r["v2_detail"]["decode_errors"], str),
    "event_kinds": (lambda r: r["v2_detail"]["event_kinds"], str),
    "unidentified_emitters": (lambda r: r["v2_detail"]["unidentified_emitters"], show_address),
    "unidentified_topics": (lambda r: r["v2_detail"]["unidentified_topics"],
                            lambda t: f"{t} ({KNOWN_TOPICS[t]})" if t in KNOWN_TOPICS else t),
    "called_contracts": (lambda r: [r["v2_detail"]["contract"] or "(없음)"],
                         lambda a: show_address(a) if a.startswith("0x") else a),
    "top_senders": (lambda r: [r["sender"]], show_address),
}


def describe(rows, reference, top=10):
    """For each property: the `top` most common values among rows with [display, count, share, share in reference]."""
    n, nr = len(rows), len(reference)
    out = {"n": n, "senders": len({r["sender"] for r in rows}), "reference_n": nr,
           "decoded_holds": sum(UNDECODED not in r["v2_reasons"] for r in rows),
           "reference_decoded_holds": sum(UNDECODED not in r["v2_reasons"] for r in reference)}
    for key, (values, display) in DESCRIBE.items():
        c = Counter(x for r in rows for x in values(r))
        ref = Counter(x for r in reference for x in values(r))
        out[key] = [[display(k), v, _r(v / n), _r(ref[k] / nr)]
                    for k, v in sorted(c.items(), key=lambda x: (-x[1], x[0]))[:top]]
    return out


# ------------------------------------------------------------------ run

def run(data):
    data = Path(data)
    rows, n_files, extra_v2 = load_rows(data)
    counts = count_check(rows, n_files)
    counts["v2_only_transactions"] = extra_v2
    rc, missing = load_receipts(data, [r["tx_hash"] for r in rows])
    counts["receipts_found"], counts["receipts_missing"] = len(rc), len(missing)
    rows = [r for r in rows if r["tx_hash"] in rc]
    for r in rows:
        r["to"] = (rc[r["tx_hash"]].get("to") or "").lower()
    feats = [receipt_features(rc[r["tx_hash"]]) for r in rows]
    impl, make_gbdt = gbdt()
    graph = json.loads((data / GRAPH).read_text(encoding="utf-8"))
    e1, ctx = experiment1(rows, feats, make_gbdt)
    e3 = experiment3(rows, feats, graph["clusters"], ctx, make_gbdt)
    e2, ranking = experiment2(rows, feats, make_gbdt)
    X = matrix(feats)
    t1, y1, _, _ = weak_labels([r["v1"] for r in rows])
    t2, y2, _, _ = weak_labels([r["v2"] for r in rows])
    leak = leakage_check([feats[i] for i in t1], y1, [feats[i] for i in t2], y2, [X[i] for i in t1],
                         [X[i] for i in t2])
    inputs = {k: sha256_file(data / p) for k, p in RUNS.items()}
    inputs["graph"] = sha256_file(data / GRAPH)
    result = {"version": VERSION, "network_requests": 0, "inputs_sha256": inputs, "counts": counts,
              "gbdt_implementation": impl, "params": {"gbdt": _params(impl), "logit": LOGIT_PARAMS}, "seed": SEED,
              "bootstrap": BOOTSTRAP, "permutations": PERMUTATIONS, "top_n": list(TOP_N),
              "features": FEATURES, "graph_features": dict(GRAPH_FEATURES, **SELF_FEATURE),
              "graph_meta": {"generated_at": graph["meta"]["generated_at"], "clusters": len(graph["clusters"]),
                             "code_sha256": graph["meta"].get("code_sha256")},
              "leakage": leak, "experiment1": e1, "experiment2": e2, "experiment3": e3}
    return result, ranking


def _params(impl):
    from model_compare import GBDT_PARAMS, LGBM_PARAMS
    return LGBM_PARAMS if impl.startswith("lightgbm") else GBDT_PARAMS


# ------------------------------------------------------------------ report

def pct(x):
    return "-" if x is None else f"{100 * x:.1f}%"


def num(x, d=3):
    return "-" if x is None else f"{x:.{d}f}"


def pval(p):
    return "-" if p is None else ("< 1e-10" if p < 1e-10 else f"{p:.2g}")


def ci(c, f=num):
    return "-" if not c else f"[{f(c[0])}, {f(c[1])}]"


def topn_table(block):
    lines = ["| N | 담은 v2 통과 | precision@N | recall@N | 무작위 기대 (건, 비율) | lift | lift 95% 구간 | p (무작위보다 많음) | N 경계 동점 |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for t in block["top_n"]:
        tie = block["ties"].get(t["n"]) or block["ties"].get(str(t["n"]))
        tie_s = f"{tie['size']}건 중 {tie['inside']}건 안" if tie and tie["size"] > 1 else "없음"
        boot = (block["bootstrap"] or {}).get(f"lift@{t['n']}")
        n_s = f"{t['n']}" + (f" (→{t['n_used']})" if t["n_used"] != t["n"] else "")
        lines.append(f"| {n_s} | {t['hits']} | {pct(t['precision'])} | {pct(t['recall'])} | "
                     f"{num(t['random_hits'], 1)}, {pct(t['random_precision'])} | {num(t['lift'], 2)} | "
                     f"{ci(boot, lambda v: num(v, 2))} | {pval(t['p_value'])} | {tie_s} |")
    return lines


def ap_line(block):
    perm = block["ap_permutation"] or {}
    boot = block["bootstrap"] or {}
    return (f"average precision **{num(block['ap'])}** (95% 구간 {ci(boot.get('ap'))}), 무작위 기준선(양성 비율) "
            f"{num(block['ap_random_baseline'])}, 무작위 순서 {perm.get('reps', '-')}회 평균 {num(perm.get('random_mean'))} "
            f"(95% {ci(perm.get('random_95'))}), 순열 p = {pval(perm.get('p_value'))}")


def summary_row(label, block):
    t = {x["n"]: x for x in block["top_n"]}
    boot = block["bootstrap"] or {}
    return (f"| {label} | {block['n']:,} | {block['positives']} ({pct(block['random_precision'])}) | "
            f"{pct(t[100]['precision'])} ({num(t[100]['lift'], 2)}배) | {t[436]['hits']}/{block['positives']} | "
            f"{num(block['ap'])} {ci(boot.get('ap'))} | {num(block['ap_random_baseline'])} | "
            f"{pval((block['ap_permutation'] or {}).get('p_value'))} |")


def sign_text(c):
    if not c:
        return "-"
    return "모델이 높음" if c[0] > 0 else "기준선이 높음" if c[1] < 0 else "0 포함, 차이 없음"


def verdict_text(block):
    boot = block["bootstrap"] or {}
    ap_ci = boot.get("ap")
    base = block["ap_random_baseline"]
    if not block["positives"]:
        return "양성이 없어 잴 수 없다"
    if ap_ci and ap_ci[0] > base:
        return "무작위보다 앞에 몰렸다 (AP 95% 구간 아래 끝이 무작위 기준선보다 높다)"
    return "무작위와 구별되지 않는다 (AP 95% 구간이 무작위 기준선을 포함하거나 더 낮다)"


def write_report(res, path):
    e1, e2, e3, c, lk = res["experiment1"], res["experiment2"], res["experiment3"], res["counts"], res["leakage"]
    a = e1["results"]
    L = []
    w = L.append
    w("# 보류 거래 우선순위 모델 (hold ranker)")
    w("")
    w("**이 모델은 판정을 하지 않는다. 검증기가 보류한 거래를 사람이 볼 순서만 정한다.** 학습 라벨은 검증기 결과(통과 = 1, "
      "해당 없음 = 0)라는 약한 라벨이지 정답이 아니다. 여기 숫자는 \"다음 버전 검증기(v2)가 통과시킨 거래를 v1 보류 목록에서 "
      "얼마나 앞에 놓았는가\"이지, 아비트라지 판정의 정확도가 아니다. v2 가 아직 못 읽는 진짜 아비트라지는 여기서 0(틀림)으로 "
      "센다.")
    w("")
    w(f"코드: `data-pipeline/hold_ranker.py` (버전 `{res['version']}`). 결과: 레포 밖 `radius-data/model/hold_ranker.json`, "
      "실험 2 순위 `radius-data/model/hold_ranking_v2.json` (전체 해시·주소, gitignore 대상). 네트워크 요청 0건. "
      "주소·거래 해시는 앞 6자·끝 4자만 적는다. 이 보고서는 `python3 data-pipeline/hold_ranker.py --offline` 이 결과에서 "
      "그대로 만든다.")
    w("")
    w("## 1. 요약")
    w("")
    for m, mt in MODELS.items():
        for s in ("all", "sender_control", "group_control"):
            b = a[m][s]
            t = {x["n"]: x for x in b["top_n"]}
            w(f"- 실험 1, {mt}, {EVAL_SETS[s]}: 보류 {b['n']:,}건 중 v2 통과 {b['positives']}건(무작위 비율 "
              f"{pct(b['random_precision'])}). 상위 100건에 {t[100]['hits']}건(precision {pct(t[100]['precision'])}, "
              f"lift {num(t[100]['lift'], 2)}), AP {num(b['ap'])} 대 기준선 {num(b['ap_random_baseline'])} → "
              f"{verdict_text(b)}.")
    w(f"- 주소 집중: v2 가 새로 통과시킨 v1 보류 {e1['concentration']['v1_hold_to_v2_validated']}건은 송신 주소 "
      f"{e1['concentration']['their_senders']}개에서 나왔고, 그중 {e1['concentration']['from_senders_with_v1_validated']}건은 "
      f"v1 에서 이미 통과 거래가 있던 주소({e1['concentration']['v1_validated_senders']}개)의 거래다. 그래서 '전체' 결과의 상당 "
      "부분은 주소(운영자)를 알아본 효과일 수 있고, 통제판을 함께 읽어야 한다.")
    for k, b in ((k, e1["baselines"][k]["all"]) for k in BASELINES):
        t = {x["n"]: x for x in b["top_n"]}
        w(f"- 모델 없는 참고 기준선 — {BASELINES[k]}"
          + (f" (`{e1['best_feature']['name']}`)" if k == "best_feature" else "")
          + f": 보류 전체에서 상위 100건에 {t[100]['hits']}건(precision {pct(t[100]['precision'])}), 상위 436 에 "
          f"{t[436]['hits']}건, AP {num(b['ap'])}. 모델이 이 기준선보다 나은지가 '모델이 필요한가'의 질문이다(4.4절).")
    for m in MODELS:
        parts = []
        for s in ("all", "sender_control"):
            d = e1["model_minus_baseline"][f"{m}-v1_reason"][s] or {}
            parts.append(f"{s}: AP 차이 {ci(d.get('ap'))} ({sign_text(d.get('ap'))}), precision@100 차이 "
                         f"{ci(d.get('precision@100'))} ({sign_text(d.get('precision@100'))}), precision@436 차이 "
                         f"{ci(d.get('precision@436'))} ({sign_text(d.get('precision@436'))})")
        w(f"- {MODELS[m]} − v1 보류 사유 기준선 (95% 구간): " + "; ".join(parts) + ".")
    up, down = [], []
    for v, blk in e3["variants"].items():
        for m in MODELS:
            for s in ("all", "sender_control", "group_control"):
                d = (blk["difference_vs_36"][m][s] or {}).get("ap")
                if d and d[0] > 0:
                    up.append(f"{v}·{MODELS[m]}·{s}")
                elif d and d[1] < 0:
                    down.append(f"{v}·{MODELS[m]}·{s}")
    w(f"- 실험 3: 그래프 특징 설정 4 × 모델 2 × 평가 집합 3 = 24개 비교 중 AP 차이의 95% 구간이 0 보다 큰 것 {len(up)}개"
      f"({', '.join(up) or '없음'}), 0 보다 작은 것 {len(down)}개({', '.join(down) or '없음'}), 나머지는 0 을 포함한다. "
      "자세한 것은 5절.")
    t2 = e2["top_100"]
    w(f"- 실험 2: v2 보류 {e2['train']['hold']:,}건의 LightGBM 상위 100건 중 {t2['decoded_holds']}건이 "
      f"`{UNDECODED}` 가 없는 보류다(전체에서는 {t2['reference_decoded_holds']:,}건). 상위 100건의 송신 주소는 "
      f"{t2['senders']}개다. 무엇에 몰렸는지는 6절. 검증기 규칙은 이번에 고치지 않았다.")
    w("")
    w("## 2. 데이터와 건수 대조")
    w("")
    w("입력: `direct_evidence/random300/results.json` (v1), `direct_evidence/random300_v2/results.json` (v2), "
      "`operator/graph.json` (운영 주체 그래프), 영수증 캐시 `answer_set/raw`·`direct_evidence/cache` (오프라인, SHA-256 확인).")
    w("")
    w("| 항목 | `DIRECT_EVIDENCE.md` 값 | 읽은 값 | 일치 |")
    w("| --- | --- | --- | --- |")
    names = {"transactions": "거래", "v1_validated": "v1 검증 통과", "v1_hold": "v1 보류", "v1_not_arbitrage": "v1 해당 없음",
             "v2_validated": "v2 검증 통과", "v2_hold": "v2 보류", "v2_not_arbitrage": "v2 해당 없음",
             "v1_validated_to_v2_validated": "v1 통과 → v2 통과", "v1_hold_to_v2_validated": "v1 보류 → v2 통과",
             "v1_not_arbitrage_to_v2_validated": "v1 해당 없음 → v2 통과"}
    for k, label in names.items():
        w(f"| {label} | {c['expected'][k]:,} | {c['read'][k]:,} | {'예' if c['match'][k] else '**아니오**'} |")
    w(f"| 영수증 캐시에 있음 / 없음 | - | {c['receipts_found']:,} / {c['receipts_missing']} | - |")
    w("")
    w("v1 → v2 상태 이동 전체: " + ", ".join(f"`{k}` {v:,}" for k, v in c["transitions"].items()) + ".")
    left = e1["train"]["left_out"]
    w(f"청산(`liquidation`)·LP 회수(`lp_redemption`) 상태는 v1 {left['liquidation']}·{left['lp_redemption']}건, v2 "
      f"{e2['train']['left_out']['liquidation']}·{e2['train']['left_out']['lp_redemption']}건이다. 있었다면 아비트라지도 "
      "'해당 없음'도 아니라서 학습에서 빼도록 코드를 짰다(0 으로 넣지 않는다).")
    w("")
    w("## 3. 약한 라벨과 특징, 라벨 누수 점검")
    w("")
    w(f"- 실험 1 학습: v1 통과 {e1['train']['positive']} = 1, v1 해당 없음 {e1['train']['negative']:,} = 0. 보류 "
      f"{e1['train']['hold']:,}건은 학습에 쓰지 않고 점수만 매긴다. 실험 2 학습: v2 통과 {e2['train']['positive']} = 1, "
      f"해당 없음 {e2['train']['negative']:,} = 0, 보류 {e2['train']['hold']:,}건에 점수.")
    w(f"- 특징: `model_compare.receipt_features` 의 36개(영수증 원문에서 바로 뽑은 개수·순증감·가스·이벤트 유무)를 그대로 쓰고, "
      "`model_compare.matrix` 로 부호 있는 로그 변환을 한다.")
    w(f"- 특징 함수의 입력은 `{', '.join(lk['feature_function_parameters'])}` 하나(영수증)뿐이다. 검증기 결과 파일의 "
      "status·gates·reasons 는 특징 계산에 들어가지 않는다. 특징 이름 중 검증기 출력처럼 보이는 단어"
      f"({', '.join(VERIFIER_WORDS)})가 들어간 것: {', '.join(lk['feature_names_with_verifier_words']) or '없음'}.")
    w("- 특징 하나만으로 약한 라벨을 가르는 정도(AUC, 0.5 = 무관, 1 또는 0 = 라벨 복사). 가장 잘 가르는 6개:")
    w("  - v1 학습: " + ", ".join(f"`{n}` {a:.3f}" for n, a in lk["most_separating_v1"]))
    w("  - v2 학습: " + ", ".join(f"`{n}` {a:.3f}" for n, a in lk["most_separating_v2"]))
    w(f"  - AUC ≥ 0.99 또는 ≤ 0.01 인 특징: {', '.join(lk['any_auc_above_0_99']) or '없음'}.")
    w("- 그래도 남는 점: (가) 특징은 검증기가 읽는 바로 그 영수증에서 나오고 일부(`start_token_returns`, 토큰 증감 수, "
      "`weth_net_after_fee_gwei`)는 검증기 규칙의 재료와 같다. 검증기 결과를 복사하지는 않지만 독립된 근거도 아니다. "
      "(나) 특징 계산은 지금 코드(v2 시점의 `direct_evidence.classify_logs`)를 쓴다. v2 에서 Balancer V3 Vault 스왑 해석이 "
      "더해져 `n_swaps`·`n_pools`·`n_balancer_v3_swaps`·`n_unidentified` 가 v1 코드와 다를 수 있다. 해당 거래는 v1 학습 행 "
      f"{lk['balancer_v3_rows_train_v1']}건, v2 학습 행 {lk['balancer_v3_rows_train_v2']}건이고(보류 쪽은 따로 세지 않았다), "
      "v1 코드로 특징을 다시 뽑는 민감도 실행은 하지 않았다.")
    w("")
    w("## 4. 실험 1: v1 만으로 학습하고 v2 결과로 확인")
    w("")
    w("v1 결과만으로 학습해 v1 보류에 점수를 매기고 내림차순으로 줄 세웠다(동점은 거래 해시 순). 'v2 통과'를 양성으로 보고 "
      "앞쪽에 얼마나 몰렸는지 쟀다. 무작위 기대값은 같은 평가 집합에서 N건을 무작위로 골랐을 때다. p 는 무작위로 N건을 골라 "
      "그만큼 이상 담을 확률(초기하분포, 정확값)이고, lift·AP 구간은 송신 주소 단위 부트스트랩"
      f"({res['bootstrap']}회, 점수는 고정하고 평가 거래만 다시 뽑음)이다. AP 의 순열 p 는 무작위 순서 {res['permutations']}회와 "
      "비교한 것이다(1000회 중 한 번도 넘지 못하면 이 방법의 최솟값 0.001 로 적힌다). 여러 N·집합·모델을 함께 보므로 "
      "p 하나하나를 독립된 증거로 읽지 않는다.")
    w("")
    w("| 모델 · 평가 집합 | 보류 | v2 통과 (비율) | precision@100 (lift) | 상위 436 에 담은 수 | AP [95%] | AP 기준선 | AP 순열 p |")
    w("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for m, mt in MODELS.items():
        for s in ("all", "sender_control", "group_control"):
            w(summary_row(f"{mt} · {s}", a[m][s]))
    for k in BASELINES:
        for s in ("all", "sender_control", "group_control"):
            w(summary_row(f"참고: {k} · {s}", e1["baselines"][k][s]))
    w("")
    for s in ("all", "sender_control", "group_control"):
        info = e1["eval_sets"][s]
        extra = (f" 뺀 송신 주소 {info['removed_senders']}개." if s == "sender_control" else
                 f" 뺀 묶음 {info['removed_groups']}개." if s == "group_control" else "")
        w(f"### 4.{['all', 'sender_control', 'group_control'].index(s) + 1} {EVAL_SETS[s]}")
        w("")
        b0 = a["gbdt"][s]
        w(f"보류 {b0['n']:,}건, v2 통과 {b0['positives']}건(송신 주소 {b0['positive_senders']}개), 평가 송신 주소 "
          f"{b0['senders']}개.{extra}")
        w("")
        for m, mt in MODELS.items():
            b = a[m][s]
            w(f"**{mt}** — {ap_line(b)}. 서로 다른 점수 {b['distinct_scores']:,}개. 판정: {verdict_text(b)}.")
            w("")
            L.extend(topn_table(b))
            w("")
    w("### 4.4 참고 기준선: 모델 없이 줄 세우기")
    w("")
    bf, rs = e1["best_feature"], e1["v1_reason_split"]
    w(f"- `best_feature`: v1 학습 행(통과 72 대 해당 없음)에서 특징 하나로 가장 잘 갈리는 것을 골랐다 → `{bf['name']}` "
      f"(학습 AUC {num(bf['train_auc'])}). 평가 보류는 고를 때 보지 않았다. 값이 같은 거래가 많아 동점이 크다.")
    w(f"- `v1_reason`: v1 보류 사유에 `{UNDECODED}` 가 없는(스왑·이벤트를 다 읽었지만 다른 근거가 pending 인) 보류를 먼저 "
      f"놓는다. 이런 보류 {rs['decoded']['n']:,}건 중 {rs['decoded']['v2_validated']}건이 v2 에서 통과했고, "
      f"`{UNDECODED}` 보류 {rs['undecoded']['n']:,}건 중에서는 {rs['undecoded']['v2_validated']}건이다. 같은 무리 안은 "
      "해시 순(사실상 무작위)이라 상위 N 값은 그 무리의 평균에 가깝다. 검증기 출력이지만 v1 시점에 있던 정보라 기준선으로 쓸 수 있다.")
    w("")
    for k in BASELINES:
        b = e1["baselines"][k]["all"]
        w(f"**{k} · 보류 전체** — {ap_line(b)}.")
        w("")
        L.extend(topn_table(b))
        w("")
    w("모델 − 기준선 차이 (같은 송신 주소 부트스트랩 표본에서 짝지어 계산, 95% 구간):")
    w("")
    w("| 비교 · 평가 집합 | AP 차이 [95%] | precision@100 차이 [95%] | precision@436 차이 [95%] |")
    w("| --- | --- | --- | --- |")
    for key, blk in e1["model_minus_baseline"].items():
        m, k = key.split("-", 1)
        for s in ("all", "sender_control", "group_control"):
            d = blk[s] or {}
            pa, pb = a[m][s], e1["baselines"][k][s]
            t_a, t_b = ({x["n"]: x for x in z["top_n"]} for z in (pa, pb))
            w(f"| {MODELS[m]} − {k} · {s} | {num(pa['ap'] - pb['ap'])} {ci(d.get('ap'))} | "
              f"{num(t_a[100]['precision'] - t_b[100]['precision'])} {ci(d.get('precision@100'))} | "
              f"{num(t_a[436]['precision'] - t_b[436]['precision'])} {ci(d.get('precision@436'))} |")
    w("")
    w("통제판(주소·묶음)의 기준선 값은 위 요약 표에 있고, 상위 N 별 값은 `hold_ranker.json` 의 `experiment1.baselines` 에 있다.")
    w("")
    w(f"LightGBM 시드 0~4 의 AP(전체): " + ", ".join(f"{k}: {v}" for k, v in e1["gbdt_seed_ap_all"].items()) +
      ". 기본 설정에 표본 추출(bagging)이 없어 시드에 따라 거의 바뀌지 않는 것이 정상이다.")
    w("")
    w("v2 가 새로 통과시킨 v1 보류의 주소별 분포(상위 10, 마지막 칸 = v1 에 통과 거래가 있던 주소인가):")
    w("")
    w("| 송신 주소 | 건수 | v1 통과 있음 |")
    w("| --- | --- | --- |")
    for addr, n, seen in e1["concentration"]["top_senders"]:
        w(f"| `{addr}` | {n} | {'예' if seen else '아니오'} |")
    w("")
    w(f"**잘못된 약한 라벨**: v1 에서 해당 없음이었다가 v2 에서 통과한 {e1['wrong_weak_labels']}건은 실험 1 학습에 0 으로 "
      "들어갔다. 그 시점에는 알 수 없었으므로 고치지 않고 그대로 두었다.")
    w("")
    w("## 5. 실험 3: 주소 관계 특징을 더하기")
    w("")
    w("36개에 운영 주체 묶음 특징을 더해 실험 1 과 똑같이 학습·평가했다. 묶음 출처 두 가지를 모두 해 봤다.")
    w("")
    for k, t in GROUP_SOURCES.items():
        st = e3["group_stats"][k]
        w(f"- `{k}`: {t}. 무작위 300개 송신 주소 중 다른 송신 주소와 같은 묶음인 것 {st['senders_in_group']}개, 송신 주소 2개 이상인 묶음 "
          f"{st['groups_with_2plus_senders']}개.")
    w("")
    w("더한 특징: " + "; ".join(f"`{n}` = {t}" for n, t in res["graph_features"].items()) + ".")
    w("")
    w("**미래 정보 차단**: 그래프 특징의 '검증 통과' 수는 모두 v1 결과에서 다시 셌다. v2 결과는 평가의 정답으로만 쓰고 특징에는 "
      "쓰지 않는다(테스트 `test_hold_ranker.py` 에서 v2 상태를 바꿔도 특징이 같은지 확인). 운영 주체 그래프의 묶음 "
      "(K1 owner, K2 코드에 박힌 호출자, K3 owner 의 자금 지원)은 owner()·바이트코드·ETH 이동 같은 확인 간선만으로 만들고 "
      "검증기 상태를 읽지 않는다(`operator_graph.py` 의 `cluster_links`). 그래프 파일이 v2 결과 파일도 읽지만 그 쓰임은 풀 "
      "사용 간선과 코드를 읽을 컨트랙트 목록이고, 두 버전의 거래·호출 컨트랙트는 같다. 그래서 묶음 구성은 v1 시점과 같다고 "
      f"보고 그대로 썼다. 다만 그래프는 검증기와 같은 마지막 블록까지의 이력으로 만들었다(파일 생성 "
      f"{res['graph_meta']['generated_at'][:10]}). `g_self_validated` 는 학습 행에서 자기 자신을 뺀 수(leave-one-out)다. 주소 누수 통제판의 평가 거래는 "
      "이 값이 모두 0 이라 이 값 자체로는 순위를 가르지 못한다. 그런데도 통제판 수치가 바뀌는 것은 학습 때 이 특징이 '주소 "
      "효과'를 가져가 다른 특징의 쓰임이 바뀌기 때문으로 보인다(원인은 따로 확인하지 않았다). 보류 전체에서의 개선에는 v1 통과 "
      "주소의 보류를 알아본 효과(주소 외우기)가 그대로 들어 있다.")
    w("")
    w("| 설정 · 모델 · 평가 집합 | 보류 | v2 통과 | precision@100 | 상위 436 에 담은 수 | AP [95%] | AP 기준선 | AP 차이 (설정 − 36개) [95%] |")
    w("| --- | --- | --- | --- | --- | --- | --- | --- |")
    for m, mt in MODELS.items():
        for s in ("all", "sender_control", "group_control"):
            b = a[m][s]
            t = {x["n"]: x for x in b["top_n"]}
            w(f"| 36개만 · {mt} · {s} | {b['n']:,} | {b['positives']} | {pct(t[100]['precision'])} | {t[436]['hits']} | "
              f"{num(b['ap'])} {ci((b['bootstrap'] or {}).get('ap'))} | {num(b['ap_random_baseline'])} | - |")
            for v, blk in e3["variants"].items():
                g = blk["results"][m][s]
                tg = {x["n"]: x for x in g["top_n"]}
                d = (blk["difference_vs_36"][m][s] or {}).get("ap")
                diff = g["ap"] - b["ap"] if g["ap"] is not None and b["ap"] is not None else None
                w(f"| +{v} · {mt} · {s} | {g['n']:,} | {g['positives']} | {pct(tg[100]['precision'])} | {tg[436]['hits']} | "
                  f"{num(g['ap'])} {ci((g['bootstrap'] or {}).get('ap'))} | {num(g['ap_random_baseline'])} | "
                  f"{num(diff, 3) if diff is not None else '-'} {ci(d)} |")
    w("")
    for v, blk in e3["variants"].items():
        w(f"- `{v}`: 평가 보류 중 같은 묶음 다른 주소에 v1 통과가 있는 거래 {blk['eval_rows_with_others_validated']:,}건"
          + (f", 자기 주소에 v1 통과가 있는 거래 {blk['eval_rows_with_self_validated']:,}건" if "eval_rows_with_self_validated" in blk else "")
          + ".")
    w("")
    w("상위 N 별 자세한 표(precision@N·recall@N·lift·p)는 `hold_ranker.json` 의 `experiment3.variants.*.results` 에 있다.")
    w("")
    w("## 6. 실험 2: v2 로 학습해 v2 보류의 순위 만들기 (규칙은 넓히지 않음)")
    w("")
    w(f"v2 통과 {e2['train']['positive']} = 1, 해당 없음 {e2['train']['negative']:,} = 0 으로 LightGBM 을 학습해 v2 보류 "
      f"{e2['train']['hold']:,}건에 점수를 매겼다. 순위 파일(레포 밖): 거래 해시, 송신 주소, 호출 대상, 점수, 순위, 로지스틱 "
      "회귀 점수·순위, 검증기 보류 사유, 해석된 스왑 종류, 해석 못 한 이벤트의 발신 컨트랙트·topic0. 이 순위는 아직 확인할 "
      "방법(다음 버전 검증기나 사람 검토)이 없으므로 맞는지 모른다. 상위 100건이 무엇에 몰려 있는지만 적는다. 건수는 상위 "
      "100건 중 그 값이 있는 거래 수(곧 백분율)이고, 괄호는 보류 전체에서 그 값이 있는 거래의 비율이다.")
    w("")
    w(f"서로 다른 점수 {e2['distinct_scores_gbdt']:,}개, 상위 N 경계 동점: "
      + (", ".join(f"N={k}: {v['size']}건 중 {v['inside']}건 안" for k, v in e2["ties_gbdt"].items()) or "없음")
      + f". LightGBM 상위 100 과 로지스틱 회귀 상위 100 이 겹치는 거래: {e2['top_100_overlap_gbdt_logit']}건.")
    w("")
    top = e2["top_100"]
    for key, title in (("reasons", "보류 사유"), ("swap_kinds", "해석된 스왑 종류"), ("decode_errors", "스왑 해석 오류"),
                       ("event_kinds", "청산·유동성·대출·플래시론 등 이벤트"),
                       ("unidentified_emitters", "해석 못 한 이벤트를 낸 컨트랙트"),
                       ("unidentified_topics", "해석 못 한 이벤트 topic0 (앞 10자)"), ("called_contracts", "호출 대상"),
                       ("top_senders", "송신 주소")):
        w(f"**{title}**: " + (", ".join(f"`{k}` {n}건 (보류 전체 {pct(ref)})" for k, n, _, ref in top[key]) or "없음"))
        w("")
    w(f"상위 100건 중 `{UNDECODED}` 가 없는 보류(스왑·이벤트는 다 읽었고 다른 근거가 pending): "
      f"{top['decoded_holds']}건. 보류 전체에서 그런 보류는 {top['reference_decoded_holds']:,}건이다.")
    w("")
    w(f"상위 100건의 송신 주소는 {top['senders']}개다. 비율은 거래 수 기준이고 한 거래가 여러 값에 해당할 수 있다.")
    w("")
    w("로지스틱 회귀 상위 100 의 보류 사유: " + ", ".join(f"`{k}` {n}건" for k, n, _, _ in e2["logit_top_100"]["reasons"]) + ".")
    w("")
    w("## 7. 시도한 설정 (전부)")
    w("")
    w("- 모델 2개: LightGBM (`model_compare.LGBM_PARAMS`, 고정, 탐색 없음), 로지스틱 회귀 (표준화 + `C=1.0`). 시드 0 보고, "
      "LightGBM 은 시드 0~4 AP 도 적음.")
    w("- 평가 집합 3개: 보류 전체, 송신 주소 통제, 송신자·호출 컨트랙트 묶음 통제.")
    w(f"- 상위 N: {', '.join(map(str, res['top_n']))} (과제에서 미리 정한 값, 결과를 본 뒤 바꾸지 않음).")
    w("- 모델 없는 참고 기준선 2개: 단일 특징 정렬, v1 보류 사유 정렬. 모델이 필요한지 보려고 **첫 실행 결과를 본 뒤** "
      "더했다(모델 쪽 설정은 그 뒤 바꾸지 않았다).")
    w("- 실험 3 의 그래프 특징 4가지: 묶음 출처(`cluster`, `call`) × 자기 주소 통과 수 포함 여부.")
    w("- 그 밖의 설정(다른 하이퍼파라미터, 다른 특징 조합, 다른 N)은 돌리지 않았다.")
    w("")
    w("## 8. 한계")
    w("")
    w("- 정답은 v2 검증기 결과다. v2 가 통과시킨 것만 양성으로 셌으므로, v2 가 아직 못 읽는 진짜 아비트라지는 순위 앞에 와도 "
      "틀린 것으로 센다. 반대로 v2 의 거짓 통과가 있으면 맞은 것으로 센다. 사람 라벨은 없다.")
    w(f"- 실험 1 의 학습 라벨 중 {e1['wrong_weak_labels']}건(v1 해당 없음 → v2 통과)은 잘못된 0 이다.")
    w("- 양성이 소수 주소에 몰려 있다(4절 주소 분포). 주소 통제판은 평가 집합에서만 그 주소를 빼고, 학습에서는 그 주소의 거래"
      "(통과·해당 없음)를 그대로 둔다.")
    w("- 특징은 검증기와 같은 영수증에서 나온다. 모델이 v2 의 새 규칙(곁가지 이벤트, 훅 V4, 수령 주소 연결 등)을 배운 것이 "
      "아니라, v2 가 통과시키기 쉬운 거래의 겉모양(스왑 수, 토큰 증감 등)을 알아본 것일 수 있다.")
    w("- 특징 계산 코드는 v2 시점 것이다(3절 (나)).")
    w("- 부트스트랩은 평가 거래만 다시 뽑고 모델은 다시 학습하지 않는다. 학습 표본의 흔들림은 구간에 들어 있지 않다.")
    w("- 실험 2 의 순위는 검증할 수단이 아직 없다. 상위 100 집계는 '다음에 볼 규칙 후보'를 고르는 참고일 뿐이다.")
    w("")
    w("## 9. 재현")
    w("")
    w("```")
    w("python3 data-pipeline/hold_ranker.py --offline")
    w("cd data-pipeline && python3 -m pytest -q test_hold_ranker.py")
    w("```")
    w("")
    w("입력 SHA-256: " + ", ".join(f"`{k}` `{v[:12]}…`" for k, v in res["inputs_sha256"].items()) +
      f". GBDT 구현: {res['gbdt_implementation']}.")
    text = "\n".join(L) + "\n"
    Path(path).write_text(text, encoding="utf-8")
    return text


# ------------------------------------------------------------------ main

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default=str(find_data(ROOT)), help="radius-data directory (default: nearest parent's)")
    ap.add_argument("--out", help="result folder (default <data>/model)")
    ap.add_argument("--report", default=str(ROOT / "data-pipeline" / "reports" / "HOLD_RANKER.md"),
                    help="markdown report; '-' to skip")
    ap.add_argument("--offline", action="store_true",
                    help="read caches only (always the case: this tool never makes a network request)")
    args = ap.parse_args()
    data = Path(args.data)
    result, ranking = run(data)
    out = Path(args.out) if args.out else data / "model"
    out.mkdir(parents=True, exist_ok=True)
    (out / "hold_ranker.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out / "hold_ranking_v2.json").write_text(json.dumps(
        {"version": VERSION, "train": result["experiment2"]["train"], "model": result["gbdt_implementation"],
         "note": "순위는 보류 거래를 볼 순서일 뿐 판정이 아니다. 동점은 거래 해시 순.", "rows": ranking},
        ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {out / 'hold_ranker.json'} and {out / 'hold_ranking_v2.json'}")
    if args.report != "-":
        write_report(result, args.report)
        print(f"wrote {args.report}")
    for m in MODELS:
        for s, b in result["experiment1"]["results"][m].items():
            t = {x["n"]: x for x in b["top_n"]}
            print(f"exp1 {m} {s}: n={b['n']} pos={b['positives']} P@100={t[100]['precision']} "
                  f"AP={b['ap']} base={b['ap_random_baseline']}")
    print(f"counts match: {all(result['counts']['match'].values())} receipts missing: "
          f"{result['counts']['receipts_missing']} network_requests=0")


if __name__ == "__main__":
    main()
