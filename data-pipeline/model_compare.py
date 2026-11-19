"""Rule baseline vs learned model on transaction-level arbitrage labels (mid-term report F-08).

Every transaction with a preliminary label (answer_set/blind + adjudication, answer_set/blind_v2 and its first run
answer_set/blind_v2_run1) gets raw features
read from its cached receipt only (no verifier output: status, gates and reasons are never features). The models are
trained and evaluated out of fold with group cross-validation: a group is a connected set of transactions that share a
sender or a called contract (public routers and ERC-4337 entry points do not join groups), so the same operator never
sits on both sides of a split. Compared on the same rows: verifier v2 and v1 (rules; hold = not positive), a gradient
boosted tree model (LightGBM if it can be imported, else sklearn HistGradientBoostingClassifier, the same
histogram-based method; the other one too, seed 0 only, when both import) and a logistic regression baseline.

Inputs (radius-data/, outside the repository; read only):
  answer_set/blind/..., answer_set/adjudication/adjudicated.csv, answer_set/predictions{,_v2}.json,
  direct_evidence/random300{,_v2}/results.json   (through evaluate_answer_set.load_inputs / build_rows)
  answer_set/blind_v2{,_run1}/{_key_DO_NOT_GIVE_LABELER.json, labeler/labels.csv}
  receipts: answer_set/raw/responses, direct_evidence/cache/responses (direct_evidence.Source, offline only)
Final label = evaluate_answer_set's rule (adjudicated true_label first, else the labeller). A transaction in several
labeller runs keeps the label of the first run read (blind, blind_v2, blind_v2_run1: the adjudicated one first, then the
second-blind run read after the verifier was frozen). `unclear` is left out. blind_v2_run1 is the run whose 3 false
positives made v2 add the full-block check to native_outflow_as_cost; --exclude-run blind_v2_run1 shows its effect.

Outputs: <out>/results.json, predictions.csv, features.csv (full hashes, stay outside the repository) and the masked
screen file mockup-data/model_compare.json. No network request is made.

Usage: python3 data-pipeline/model_compare.py [--data <radius-data>] [--out <radius-data>/model]
       [--screen mockup-data/model_compare.json | -] [--gbdt auto|lightgbm|sklearn] [--exclude-run blind_v2_run1]
"""
import argparse
import csv
from collections import Counter, defaultdict
import json
import math
from pathlib import Path

from direct_evidence import (BALANCER_V3_VAULT, PUBLIC_ROUTERS, USDC, WETH, Source, address_topic, classify_logs,
                             net_deltas, subject_of, wrap_adjusted)
from evaluate_answer_set import (build_rows, label_class, load_inputs, mask_tx, ratio, read_csv, sha256_file,
                                 verifier_class)
from pipeline import integer, now
from screen_scoring import ENTRYPOINTS

ROOT = Path(__file__).resolve().parent.parent
VERSION = "model-compare-v1"
CACHES = ("answer_set/raw", "direct_evidence/cache")
SEEDS = (0, 1, 2, 3, 4)  # seed 0 is the reported run; the others only show how much a reshuffle moves it
N_SPLITS = 5
BOOTSTRAP = 1000
# Fixed, untuned parameters (no search on 600 rows with preliminary labels).
GBDT_PARAMS = dict(learning_rate=0.05, max_iter=200, max_leaf_nodes=15, min_samples_leaf=10)
LGBM_PARAMS = dict(learning_rate=0.05, n_estimators=200, num_leaves=15, min_child_samples=10, verbose=-1, n_jobs=1,
                   deterministic=True)
LOGIT_PARAMS = dict(C=1.0, max_iter=5000)
THRESHOLD = 0.5
# Second blind labeller runs, in the order read (a transaction already read keeps its label). blind_v2_run1 came first
# in time, but v2 was adjusted after reading it, so the run read after the verifier was frozen goes first.
BLIND_RUNS = ("blind_v2", "blind_v2_run1")
LABELS_SOURCE = "독립 판정 에이전트 라벨(1차 328건 + 2차 2회차 300건 + 2차 1회차 300건) + 1차 재판정 58건. 사람 라벨 아님"

# Raw receipt features: name -> plain description (screen and report use these words).
FEATURES = {
    "n_logs": "로그 수",
    "n_transfers": "토큰 전송(Transfer) 수",
    "n_swaps": "스왑 이벤트 수",
    "n_v2_swaps": "V2형 풀 스왑 수 (Uniswap V2·Aerodrome)",
    "n_v3_swaps": "V3형 풀 스왑 수 (Uniswap V3·Pancake)",
    "n_v4_swaps": "Uniswap V4 스왑 수",
    "n_balancer_v3_swaps": "Balancer V3 스왑 수",
    "n_pools": "서로 다른 풀 수",
    "n_tokens": "전송된 토큰 종류 수",
    "n_emitters": "로그를 낸 서로 다른 컨트랙트 수",
    "start_token_returns": "처음 내보낸 토큰을 같은 거래에서 받기도 했나 (로그 순서 무관)",
    "start_token_net_sign": "처음 내보낸 토큰의 순증감 부호 (+1·0·-1)",
    "any_token_in_and_out": "주고받은 토큰이 하나라도 있나",
    "group_tokens_up": "송신자+호출 컨트랙트: 늘어난 토큰 수",
    "group_tokens_down": "송신자+호출 컨트랙트: 줄어든 토큰 수",
    "sender_tokens_up": "송신자: 늘어난 토큰 수",
    "sender_tokens_down": "송신자: 줄어든 토큰 수",
    "contract_tokens_up": "호출 컨트랙트: 늘어난 토큰 수",
    "contract_tokens_down": "호출 컨트랙트: 줄어든 토큰 수",
    "weth_net_gwei": "송신자+호출 컨트랙트의 WETH 순증감 (gwei, 포장·풀기 반영)",
    "usdc_net_raw": "송신자+호출 컨트랙트의 USDC 순증감 (원시 단위)",
    "weth_net_after_fee_gwei": "WETH 순증감 - 가스·L1 비용 (gwei)",
    "gas_used": "사용 가스",
    "gas_price_wei": "가스 가격 (wei)",
    "l2_fee_gwei": "L2 실행 비용 (gwei)",
    "l1_fee_gwei": "L1 데이터 비용 (gwei)",
    "tx_index": "블록 안 거래 순서",
    "success": "실행 성공",
    "has_flash_loan": "플래시론 이벤트",
    "has_liquidation": "청산 이벤트",
    "has_liquidity": "유동성 공급·회수 이벤트",
    "has_lending": "대출·이자·보상 이벤트",
    "n_unidentified": "이름을 모르는 이벤트 수",
    "n_wraps": "WETH 포장·풀기 수",
    "to_public_router": "호출 대상이 공개 라우터",
    "to_entrypoint": "호출 대상이 ERC-4337 진입점",
}
FEATURE_NAMES = tuple(FEATURES)


# ------------------------------------------------------------------ labels

def labelled_transactions(data, exclude=()):
    """One row per transaction with a preliminary label: hash, run, set, final label, v1/v2 verifier status.
    exclude: names in BLIND_RUNS to leave out (sensitivity only)."""
    _, v2 = load_inputs(data, version="v2")
    _, v1 = load_inputs(data, version="v1")
    v1_status = {r["tx_hash"]: r["status"] for r in build_rows(v1)}
    rows = {}
    for r in build_rows(v2):
        rows[r["tx_hash"]] = dict(tx_hash=r["tx_hash"], run="blind", source=r["source"], label=r["label"],
                                  adjudicated=bool(r["adj"]), hold_reason=(r["adj"] or {}).get("hold_reason_category") or "",
                                  v2=r["status"], v1=v1_status[r["tx_hash"]])
    st2 = {e["tx_hash"].lower(): e["status"] for e in v2["random300"]["episodes"]}
    st1 = {e["tx_hash"].lower(): e["status"] for e in v1["random300"]["episodes"]}
    for run in BLIND_RUNS:
        b = Path(data) / "answer_set" / run
        key_path = b / "_key_DO_NOT_GIVE_LABELER.json"
        if run in exclude or not key_path.exists():
            continue
        labels = {r["id"]: r["label"] for r in read_csv(b / "labeler" / "labels.csv")}
        for k in json.loads(key_path.read_text(encoding="utf-8")):
            h = k["tx_hash"].lower()
            if h in rows:  # the run read first wins (the first blind may be adjudicated)
                continue
            rows[h] = dict(tx_hash=h, run=run, source=k["source"], label=labels[k["id"]], adjudicated=False,
                           hold_reason="", v2=st2[h], v1=st1[h])
    return list(rows.values())


# ------------------------------------------------------------------ features (pure, tested offline)

def receipt_features(receipt):
    """Raw features of one receipt. Subject = sender + called contract (a public router is not the sender's side)."""
    c = classify_logs(receipt["logs"])
    eoa, to = receipt["from"].lower(), (receipt.get("to") or "").lower()
    subject = subject_of(receipt)
    swaps, vault = c["swap_logs"], c["vault_swap_logs"]
    kinds = Counter(s["kind"] for s in swaps)
    pools = {s["emitter"] + (":" + s["topics"][1] if s["kind"] == "uniswap_v4" and len(s["topics"]) > 1 else "")
             for s in swaps} | {address_topic(v["topics"][1]) for v in vault if len(v["topics"]) > 1}
    transfers = sorted(c["transfers"], key=lambda t: t["log_index"])
    deltas = lambda accounts: wrap_adjusted(net_deltas(transfers, accounts), c["wraps"], accounts)
    group, own = deltas(subject), deltas({eoa})
    contract = deltas({to}) if to in subject and to != eoa else {}  # a public router is not the called contract side
    sent = [t for t in transfers if t["sender"] in subject and t["recipient"] not in subject]
    start = sent[0] if sent else None
    # Order-free on purpose: nested swap callbacks can log the return before the first payment.
    received = {t["token"] for t in transfers if t["recipient"] in subject and t["sender"] not in subject}
    returns = bool(start) and start["token"] in received
    up = lambda d: sum(v > 0 for v in d.values())
    down = lambda d: sum(v < 0 for v in d.values())
    l2_fee = integer(receipt["gasUsed"]) * integer(receipt.get("effectiveGasPrice") or 0)
    l1_fee = integer(receipt.get("l1Fee") or 0)
    weth = group.get(WETH, 0)
    start_net = group.get(start["token"], 0) if start else 0
    return {
        "n_logs": len(receipt["logs"]),
        "n_transfers": len(transfers),
        "n_swaps": len(swaps) + len(vault),
        "n_v2_swaps": kinds["uniswap_v2"] + kinds["aerodrome_v2"],
        "n_v3_swaps": kinds["v3_compatible"] + kinds["pancake_v3"],
        "n_v4_swaps": kinds["uniswap_v4"],
        "n_balancer_v3_swaps": sum(v["emitter"] == BALANCER_V3_VAULT for v in vault),
        "n_pools": len(pools),
        "n_tokens": len({t["token"] for t in transfers}),
        "n_emitters": len({log["address"].lower() for log in receipt["logs"]}),
        "start_token_returns": int(returns),
        "start_token_net_sign": (start_net > 0) - (start_net < 0),
        "any_token_in_and_out": int(bool(received & {t["token"] for t in sent})),
        "group_tokens_up": up(group), "group_tokens_down": down(group),
        "sender_tokens_up": up(own), "sender_tokens_down": down(own),
        "contract_tokens_up": up(contract), "contract_tokens_down": down(contract),
        "weth_net_gwei": weth / 1e9,
        "usdc_net_raw": group.get(USDC, 0),
        "weth_net_after_fee_gwei": (weth - l2_fee - l1_fee) / 1e9,
        "gas_used": integer(receipt["gasUsed"]),
        "gas_price_wei": integer(receipt.get("effectiveGasPrice") or 0),
        "l2_fee_gwei": l2_fee / 1e9,
        "l1_fee_gwei": l1_fee / 1e9,
        "tx_index": integer(receipt["transactionIndex"]),
        "success": int(integer(receipt["status"]) == 1),
        "has_flash_loan": int(bool(c["flash"])),
        "has_liquidation": int(bool(c["liquidation"])),
        "has_liquidity": int(bool(c["liquidity"])),
        "has_lending": int(bool(c["lending"])),
        "n_unidentified": len(c["unidentified"]),
        "n_wraps": len(c["wraps"]),
        "to_public_router": int(to in PUBLIC_ROUTERS),
        "to_entrypoint": int(to in ENTRYPOINTS),
    }


def slog(x):
    """Signed log scale for heavy-tailed counts and amounts (monotone, so trees are unaffected)."""
    return math.copysign(math.log1p(abs(x)), x)


def matrix(feature_rows):
    return [[slog(float(f[n])) for n in FEATURE_NAMES] for f in feature_rows]


def receipts(data, hashes):
    """Receipts from the existing raw caches, offline (checksum checked by Source). Missing ones raise."""
    sources = [Source(Path(data) / c, offline=True) for c in CACHES]
    out = {}
    for h in hashes:
        for s in sources:
            try:
                out[h] = s.call("eth_getTransactionReceipt", [h])
                break
            except RuntimeError:
                continue
        else:
            raise SystemExit(f"영수증 캐시에 없음: {mask_tx(h)}")
    return out


# ------------------------------------------------------------------ groups

def operator_groups(pairs):
    """Connected components over (sender, called contract). Public routers / entry points do not connect anything.
    pairs: list of (sender, to). Returns a group id per pair (the smallest member address)."""
    parent = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for sender, to in pairs:
        find(sender)
        if to and to not in PUBLIC_ROUTERS and to not in ENTRYPOINTS:
            a, b = find(sender), find(to)
            if a != b:
                parent[max(a, b)] = min(a, b)
    return [find(sender) for sender, _ in pairs]


# ------------------------------------------------------------------ metrics

def f1_of(tp, fp, fn):
    return round(2 * tp / (2 * tp + fp + fn), 4) if tp else 0.0


def scores(pred, truth):
    """Precision, recall (Wilson 95%), F1 and counts. pred/truth: lists of bools."""
    tp = sum(p and t for p, t in zip(pred, truth))
    fp = sum(p and not t for p, t in zip(pred, truth))
    fn = sum(t and not p for p, t in zip(pred, truth))
    return {"n": len(truth), "positives": sum(truth), "tp": tp, "fp": fp, "fn": fn,
            "precision": ratio(tp, tp + fp), "recall": ratio(tp, tp + fn), "f1": f1_of(tp, fp, fn)}


def bootstrap_f1(preds, truth, groups, rng, reps=BOOTSTRAP):
    """Group bootstrap: 95% percentile interval of F1 per method, and of the paired F1 differences."""
    by_group = defaultdict(list)
    for i, g in enumerate(groups):
        by_group[g].append(i)
    keys = sorted(by_group)
    draws = {m: [] for m in preds}
    for _ in range(reps):
        idx = [i for g in rng.choice(len(keys), len(keys)) for i in by_group[keys[g]]]
        for m, p in preds.items():
            tp = sum(p[i] and truth[i] for i in idx)
            fp = sum(p[i] and not truth[i] for i in idx)
            fn = sum(truth[i] and not p[i] for i in idx)
            draws[m].append(2 * tp / (2 * tp + fp + fn) if tp else 0.0)
    pct = lambda xs: [round(float(x), 4) for x in _percentiles(xs)]
    return draws, {m: pct(v) for m, v in draws.items()}


def _percentiles(xs):
    s = sorted(xs)
    at = lambda q: s[min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))]
    return at(0.025), at(0.975)


def overlap(a, b):
    return a is not None and b is not None and a[0] <= b[1] and b[0] <= a[1]


def verdict(a, b, name_a, name_b):
    """Plain verdict between two methods on one subset: CIs overlap -> no difference."""
    out = {}
    for metric in ("precision", "recall"):
        ca, cb = a[metric]["ci"], b[metric]["ci"]
        if ca is None or cb is None:
            out[metric] = "비교 불가 (한쪽 분모 0)"
        elif overlap(ca, cb):
            out[metric] = "차이 없음 (95% 구간 겹침)"
        else:
            out[metric] = f"{name_a if a[metric]['value'] > b[metric]['value'] else name_b} 쪽이 높음 (95% 구간 안 겹침)"
    fa, fb = a.get("f1_ci"), b.get("f1_ci")
    out["f1"] = ("차이 없음 (95% 구간 겹침)" if overlap(fa, fb) else
                 f"{name_a if a['f1'] > b['f1'] else name_b} 쪽이 높음 (95% 구간 안 겹침)")
    return out


# ------------------------------------------------------------------ models

def gbdt(choice="auto"):
    """LightGBM when it can be imported (choice auto/lightgbm); otherwise, or with choice sklearn, sklearn's
    histogram-based gradient boosting (the same method). Returns (name with version, factory(seed))."""
    if choice != "sklearn":
        try:
            import lightgbm
            return (f"lightgbm.LGBMClassifier {lightgbm.__version__}",
                    lambda seed: lightgbm.LGBMClassifier(random_state=seed, **LGBM_PARAMS))
        except ImportError:
            if choice == "lightgbm":
                raise SystemExit("lightgbm 을 import 할 수 없습니다 (pip install lightgbm 후 다시 실행)")
    import sklearn
    from sklearn.ensemble import HistGradientBoostingClassifier
    return (f"sklearn.ensemble.HistGradientBoostingClassifier {sklearn.__version__}",
            lambda seed: HistGradientBoostingClassifier(random_state=seed, **GBDT_PARAMS))


def alternative_gbdt(impl):
    """The other GBDT implementation than impl, or None when it cannot be imported (run on seed 0 only, so the screen
    shows how much the reported numbers depend on whether lightgbm is installed)."""
    if impl.startswith("lightgbm"):
        return gbdt("sklearn")
    try:
        return gbdt("lightgbm")
    except SystemExit:
        return None


def logit(seed):
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    return make_pipeline(StandardScaler(), LogisticRegression(random_state=seed, **LOGIT_PARAMS))


def folds(y, groups, seed, n_splits=N_SPLITS):
    """Fold index per row; a group never spans two folds."""
    from sklearn.model_selection import StratifiedGroupKFold
    fold = [None] * len(y)
    for k, (_, test) in enumerate(StratifiedGroupKFold(n_splits, shuffle=True, random_state=seed).split(y, y, groups)):
        for i in test:
            fold[i] = k
    return fold


def out_of_fold(X, y, fold, make, seed, importance=False):
    """Out-of-fold probabilities; with importance=True also permutation importance (average precision) per fold."""
    import numpy as np
    from sklearn.inspection import permutation_importance
    X, y = np.asarray(X), np.asarray(y)
    prob = np.zeros(len(y))
    drops = []
    for k in sorted(set(fold)):
        test = np.array([f == k for f in fold])
        model = make(seed).fit(X[~test], y[~test])
        prob[test] = model.predict_proba(X[test])[:, 1]
        if importance and 0 < y[test].sum() < test.sum():
            r = permutation_importance(model, X[test], y[test], scoring="average_precision", n_repeats=10,
                                       random_state=seed)
            drops.append(r.importances_mean)
    imp = [round(float(v), 4) for v in np.mean(drops, axis=0)] if drops else None
    return [round(float(p), 4) for p in prob], imp


def logit_coefficients(X, y, seed=0):
    """Standardized coefficients of the logistic baseline fitted on all rows (for reading only)."""
    model = logit(seed).fit(X, y)
    return [round(float(c), 4) for c in model[-1].coef_[0]]


# ------------------------------------------------------------------ comparison

METHODS = ("v2", "v1", "gbdt", "logit")
METHOD_TEXT = {"v2": "검증기 v2 (규칙)", "v1": "검증기 v1 (규칙)", "gbdt": "GBDT (학습 모델)", "logit": "로지스틱 회귀 (학습 기준선)",
               "gbdt_alt": "GBDT 다른 구현 (참고)"}
SUBSETS = {
    "answer_set": ("정답셋 (공개 블록에서 검증기와 무관하게 고른 거래)", lambda r: r["source"] == "answer_set"),
    "answer_set_not_adjudicated": ("정답셋 중 재판정 58건 밖 (v2 규칙이 덜 맞춰진 쪽)",
                                   lambda r: r["source"] == "answer_set" and not r["adjudicated"]),
    "all": ("라벨 있는 거래 전체 (300개 주소 거래 포함)", lambda r: True),
}
CAUSES = {
    ("hold", True, True): "규칙 보류 · 모델 양성 · 라벨 아비트라지 (모델이 맞음: 규칙은 근거를 다 확인하지 못해 미룸)",
    ("hold", True, False): "규칙 보류 · 모델 양성 · 라벨 아님 (모델 거짓 양성)",
    ("negative", True, True): "규칙 아님 · 모델 양성 · 라벨 아비트라지 (규칙 놓침)",
    ("negative", True, False): "규칙 아님 · 모델 양성 · 라벨 아님 (모델 거짓 양성)",
    ("positive", False, True): "규칙 검증 · 모델 음성 · 라벨 아비트라지 (모델 놓침)",
    ("positive", False, False): "규칙 검증 · 모델 음성 · 라벨 아님 (규칙 거짓 양성)",
}


def compare(rows, feats, seeds=SEEDS, gbdt_choice="auto"):
    """rows: labelled transactions (unclear removed) with sender/to; feats: feature dict per row (same order)."""
    import numpy as np
    X, y = matrix(feats), [int(label_class(r["label"]) == "positive") for r in rows]
    groups = operator_groups([(r["sender"], r["to"]) for r in rows])
    impl, make_gbdt = gbdt(gbdt_choice)
    alt = alternative_gbdt(impl)
    runs = {}
    for seed in seeds:
        fold = folds(y, groups, seed)
        g, gi = out_of_fold(X, y, fold, make_gbdt, seed, importance=seed == seeds[0])
        l, li = out_of_fold(X, y, fold, logit, seed, importance=seed == seeds[0])
        runs[seed] = dict(fold=fold, gbdt=g, logit=l, gbdt_importance=gi, logit_importance=li)
    main = runs[seeds[0]]
    methods = METHODS
    if alt:
        main["gbdt_alt"], _ = out_of_fold(X, y, main["fold"], alt[1], seeds[0])
        methods = METHODS + ("gbdt_alt",)
    pred = {"v2": [verifier_class(r["v2"]) == "positive" for r in rows],
            "v1": [verifier_class(r["v1"]) == "positive" for r in rows],
            **{m: [p >= THRESHOLD for p in main[m]] for m in methods[2:]}}
    truth = [bool(v) for v in y]
    rng = np.random.default_rng(0)

    subsets = {}
    for name, (text, keep) in SUBSETS.items():
        idx = [i for i, r in enumerate(rows) if keep(r)]
        sub = {m: [pred[m][i] for i in idx] for m in methods}
        t, g = [truth[i] for i in idx], [groups[i] for i in idx]
        draws, f1_ci = bootstrap_f1(sub, t, g, rng)
        block = {m: dict(scores(sub[m], t), f1_ci=f1_ci[m]) for m in methods}
        diffs = {}
        pairs = (("gbdt", "v2"), ("logit", "v2"), ("gbdt", "logit"), ("v2", "v1"))
        pairs += (("gbdt_alt", "v2"),) if alt else ()
        for a, b in pairs:
            d = [x - z for x, z in zip(draws[a], draws[b])]
            lo, hi = _percentiles(d)
            diffs[f"{a}_vs_{b}"] = {"f1_diff": round(block[a]["f1"] - block[b]["f1"], 4),
                                    "f1_diff_ci": [round(lo, 4), round(hi, 4)],
                                    "verdict": verdict(block[a], block[b], METHOD_TEXT[a], METHOD_TEXT[b])}
        stab = {m: [scores([p >= THRESHOLD for p in (runs[s][m][i] for i in idx)], t) for s in seeds]
                for m in ("gbdt", "logit")}
        # Per seed also the precision against v2's: the precision verdict sits near the overlap edge.
        subsets[name] = {"text": text, "n": len(idx), "groups": len(set(g)), "positives": sum(t), "methods": block,
                         "pairs": diffs,
                         "seed_f1": {m: {"seeds": list(seeds), "f1": [x["f1"] for x in v],
                                         "min": min(x["f1"] for x in v), "max": max(x["f1"] for x in v),
                                         "precision": [[x["precision"]["k"], x["precision"]["n"]] for x in v],
                                         "precision_overlaps_v2": [
                                             overlap(x["precision"]["ci"], block["v2"]["precision"]["ci"]) for x in v]}
                                     for m, v in stab.items()}}

    # Holds of v2: how many are arbitrage, and what the model says about them.
    hold = [i for i, r in enumerate(rows) if r["v2"] == "hold"]
    hold_block = {"n": len(hold), "arbitrage": sum(truth[i] for i in hold)}
    for m in ("gbdt", "logit"):
        hold_block[m] = scores([pred[m][i] for i in hold], [truth[i] for i in hold])
    decided = [i for i, r in enumerate(rows) if r["v2"] != "hold"]
    hold_block["v2_decided_accuracy"] = ratio(sum(pred["v2"][i] == truth[i] for i in decided), len(decided))

    order = sorted(range(len(FEATURE_NAMES)), key=lambda j: -(main["gbdt_importance"] or [0] * len(FEATURE_NAMES))[j])
    coef = logit_coefficients(np.asarray(X), np.asarray(y))
    importance = [{"feature": FEATURE_NAMES[j], "text": FEATURES[FEATURE_NAMES[j]],
                   "gbdt_drop": main["gbdt_importance"][j] if main["gbdt_importance"] else None,
                   "logit_drop": main["logit_importance"][j] if main["logit_importance"] else None,
                   "logit_coef": coef[j]} for j in order]
    top = [x["feature"] for x in importance[:6]]

    disagreements = []
    for i, r in enumerate(rows):
        if pred["v2"][i] == pred["gbdt"][i]:
            continue
        vc = verifier_class(r["v2"])
        disagreements.append({
            "i": i, "tx_hash": r["tx_hash"], "run": r["run"], "source": r["source"], "label": r["label"],
            "v2": r["v2"], "v1": r["v1"],
            "gbdt_prob": main["gbdt"][i], "logit_prob": main["logit"][i],
            "right": "rule" if pred["v2"][i] == truth[i] else "model",
            "cause": CAUSES[(vc if vc != "abstain" else "hold", pred["gbdt"][i], truth[i])],
            "v2_reasons": r.get("v2_reasons", []), "hold_reason": r["hold_reason"],
            "features": {n: feats[i][n] for n in top}})
    return {
        "gbdt_implementation": impl, "gbdt_alt_implementation": alt[0] if alt else None, "groups": len(set(groups)),
        "largest_group": max(Counter(groups).values()),
        "rows": len(rows), "positives": sum(y),
        "subsets": subsets, "hold": hold_block, "importance": importance, "top_features": top,
        "disagreements": disagreements,
        "disagreement_causes": dict(Counter(d["cause"] for d in disagreements).most_common()),
        "disagreement_v2_reasons": dict(Counter(x for d in disagreements for x in d["v2_reasons"]).most_common()),
        "per_row": {"groups": groups, "fold": main["fold"], "gbdt": main["gbdt"], "logit": main["logit"],
                    "gbdt_alt": main.get("gbdt_alt")},
    }


# ------------------------------------------------------------------ run and export

def run(data, gbdt_choice="auto", exclude=()):
    rows = labelled_transactions(data, exclude)
    unclear = [r for r in rows if label_class(r["label"]) == "excluded"]
    rows = [r for r in rows if label_class(r["label"]) != "excluded"]
    rc = receipts(data, [r["tx_hash"] for r in rows])
    _, v2 = load_inputs(data, version="v2")
    reasons = {e["tx_hash"].lower(): e.get("reasons", [])
               for e in v2["random300"]["episodes"] + v2["predictions"]["episodes"]}
    for r in rows:
        r.update(sender=rc[r["tx_hash"]]["from"].lower(), to=(rc[r["tx_hash"]].get("to") or "").lower(),
                 v2_reasons=reasons.get(r["tx_hash"], []))
    feats = [receipt_features(rc[r["tx_hash"]]) for r in rows]
    result = compare(rows, feats, gbdt_choice=gbdt_choice)
    result.update(version=VERSION, generated_at=now(), labels_source=LABELS_SOURCE, network_requests=0,
                  unclear_excluded=len(unclear), threshold=THRESHOLD, n_splits=N_SPLITS, seeds=list(SEEDS),
                  params={"gbdt": LGBM_PARAMS if result["gbdt_implementation"].startswith("lightgbm") else GBDT_PARAMS,
                          "logit": LOGIT_PARAMS}, logit_implementation=f"sklearn LogisticRegression {_sklearn_version()}",
                  excluded_runs=list(exclude), label_counts=dict(Counter(r["label"] for r in rows)),
                  set_counts=dict(Counter(f'{r["run"]}:{r["source"]}' for r in rows)),
                  features=FEATURES)
    return rows, feats, result


def _sklearn_version():
    import sklearn
    return sklearn.__version__


def screen_view(result):
    """Masked copy for mockup-data/model_compare.json: no full hash or address."""
    keep = ("version", "generated_at", "labels_source", "network_requests", "gbdt_implementation",
            "gbdt_alt_implementation", "logit_implementation", "excluded_runs", "groups", "largest_group", "rows",
            "positives", "unclear_excluded", "threshold", "n_splits", "seeds", "params",
            "label_counts", "set_counts", "subsets", "hold", "importance", "top_features", "disagreement_causes",
            "disagreement_v2_reasons", "features")
    out = {k: result[k] for k in keep}
    out["disagreements"] = [dict({k: d[k] for k in ("run", "source", "label", "v2", "v1", "gbdt_prob", "logit_prob",
                                                     "right", "cause", "v2_reasons", "hold_reason", "features")},
                                 tx=mask_tx(d["tx_hash"])) for d in result["disagreements"]]
    return out


def write_outputs(out_dir, rows, feats, result, generated_from):
    out_dir.mkdir(parents=True, exist_ok=True)
    full = dict(result, generated_from=generated_from)
    pr = full.pop("per_row")
    (out_dir / "results.json").write_text(json.dumps(full, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with open(out_dir / "predictions.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["tx_hash", "run", "source", "label", "adjudicated", "sender", "to", "group", "fold", "v2", "v1",
                    "gbdt_prob", "logit_prob", "gbdt_alt_prob"])
        for i, r in enumerate(rows):
            w.writerow([r["tx_hash"], r["run"], r["source"], r["label"], int(r["adjudicated"]), r["sender"], r["to"],
                        pr["groups"][i], pr["fold"][i], r["v2"], r["v1"], pr["gbdt"][i], pr["logit"][i],
                        pr["gbdt_alt"][i] if pr["gbdt_alt"] else ""])
    with open(out_dir / "features.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["tx_hash", *FEATURE_NAMES])
        for r, x in zip(rows, feats):
            w.writerow([r["tx_hash"], *(x[n] for n in FEATURE_NAMES)])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default=str(ROOT.parent / "radius-data"), help="radius-data directory")
    ap.add_argument("--out", help="result folder (default <data>/model)")
    ap.add_argument("--screen", default=str(ROOT / "mockup-data" / "model_compare.json"),
                    help="masked screen file; '-' to skip")
    ap.add_argument("--gbdt", choices=("auto", "lightgbm", "sklearn"), default="auto",
                    help="auto: LightGBM if importable, else sklearn HistGradientBoostingClassifier")
    ap.add_argument("--exclude-run", action="append", default=[], choices=BLIND_RUNS,
                    help="leave a second-blind run out (sensitivity only)")
    args = ap.parse_args()
    data = Path(args.data)
    rows, feats, result = run(data, args.gbdt, tuple(args.exclude_run))
    paths, _ = load_inputs(data)
    generated_from = {k: sha256_file(p) for k, p in paths.items()}
    for name in BLIND_RUNS:
        b2 = data / "answer_set" / name
        for k, p in ((f"{name}_key", b2 / "_key_DO_NOT_GIVE_LABELER.json"),
                     (f"{name}_labels", b2 / "labeler" / "labels.csv")):
            if p.exists() and name not in args.exclude_run:
                generated_from[k] = sha256_file(p)
    write_outputs(Path(args.out) if args.out else data / "model", rows, feats, result, generated_from)
    if args.screen != "-":
        view = screen_view(result)
        view["generated_from"] = generated_from
        Path(args.screen).write_text(json.dumps(view, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {args.screen}")
    for name, s in result["subsets"].items():
        line = " · ".join(f'{m} P {s["methods"][m]["precision"]["k"]}/{s["methods"][m]["precision"]["n"]} '
                          f'R {s["methods"][m]["recall"]["k"]}/{s["methods"][m]["recall"]["n"]} F1 {s["methods"][m]["f1"]}'
                          for m in s["methods"])
        print(f"{name} (n={s['n']}, groups={s['groups']}): {line}")
    print(f"gbdt={result['gbdt_implementation']} alt={result['gbdt_alt_implementation']} "
          f"rows={result['rows']} groups={result['groups']} "
          f"disagreements={len(result['disagreements'])} network_requests=0")


if __name__ == "__main__":
    main()
