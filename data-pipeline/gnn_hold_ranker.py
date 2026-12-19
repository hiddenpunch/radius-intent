"""GNN hold ranker (prototype): a GNN on each transaction's token-flow graph next to hold_ranker's LightGBM, same protocol.

The model is not a judge: it only orders the verifier's hold transactions for review. Weak labels as in hold_ranker
(arbitrage_validated = 1, not_arbitrage = 0, hold = scored only). Every input comes from the receipt alone
(direct_evidence.classify_logs, the same transfer / swap / wrap extraction model_compare.receipt_features uses); no
verifier status, gate or reason enters a graph or a feature (HOLD_RANKER.md §3).

Graph of one transaction: nodes = the sender, the called contract (`to`), every address in an ERC-20 Transfer or a WETH
deposit/withdrawal, and every swap emitter; edges = Transfers (from -> to) and WETH wraps (WETH contract -> account
for a deposit, account -> WETH contract for a withdrawal), each also added reversed with a flag. Receipts carry no
native value, so plain ETH moves are not edges.

Model: GINEConv x 3 (hidden 64) -> global mean + max pool -> MLP head, BCE with pos_weight = negatives / positives.
Seed s holds out fold s of a sender-grouped 5-fold split of the training rows for early stopping (no sender on both
sides); the 5 seeds' probabilities are averaged for ranking. Two variants: graph only, and graph + the 36 receipt
features (model_compare.matrix, standardised on the training rows) concatenated before the head.

Experiment A: train on v1 labels, score v1 holds, positives = v2 validated (hold_ranker experiment 1).
Experiment B: train on v2 labels, score v2 holds, positives = v3 validated. v3 rules were partly written by reading
LightGBM's top-ranked v2 holds, so B may favour LightGBM.
LightGBM and logistic regression are refitted in the same run (hold_ranker.fit_scores, seed 0) so all use identical rows
and evaluation sets; metrics, sender bootstrap, permutation p and paired differences are hold_ranker's functions.
Ensembles: (1) rank average GNN + LightGBM, (2) weighted rank average with the weight chosen on out-of-fold training
scores, (3) logistic-regression stacking on out-of-fold scores of GNN, LightGBM and logistic regression, (4) rank average
GNN + features and LightGBM. Weights and stacker see only the training version's labels on training rows (sender folds);
never the holds, the later version or any verifier status.

Inputs (radius-data/, read only): direct_evidence/random300{,_v2,_v3}/results.json, receipt caches (offline).
Outputs: <data>/model/gnn/results.json, <data>/model/gnn/scores.json (full hashes, outside the repository) and
data-pipeline/reports/GNN_HOLD_RANKER.md (masked).

Usage: python3 data-pipeline/gnn_hold_ranker.py [--data <radius-data>] [--out <radius-data>/model/gnn]
       [--report data-pipeline/reports/GNN_HOLD_RANKER.md | -] [--workers 5] [--report-only]
"""
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import platform
import time

from direct_evidence import PUBLIC_ROUTERS, USDC, WETH, ZERO, classify_logs, net_deltas, subject_of, wrap_adjusted
from evaluate_answer_set import mask_addr, sha256_file
import hold_ranker as hr
from model_compare import FEATURE_NAMES, gbdt, matrix, receipt_features
from operator_graph import find_data
from screen_scoring import ENTRYPOINTS

ROOT = Path(__file__).resolve().parent.parent
VERSION = "gnn-hold-ranker-v1"
SEEDS = (0, 1, 2, 3, 4)
N_FOLDS = 5
RUNS = dict(hr.RUNS, v3="direct_evidence/random300_v3/results.json")
# Base 의 달러 스테이블코인 (USDC, USDbC, DAI, USDT). 그 밖은 "기타" 토큰.
STABLES = {USDC, "0xd9aaec86b65d86f6a7b5b1b0c42ffa531710b6ca", "0x50c5725949a6f0c72e6c4a641f24049a917db0cb",
           "0xfde4c96c8593536e31f229ea8f37b2ada2699bb2"}
NODE_FEATURES = ("is_sender", "is_tx_to", "is_subject", "is_public_router", "is_entrypoint", "emitted_swap",
                 "is_token_contract", "is_zero_address", "is_weth_contract", "log_in_degree", "log_out_degree",
                 "log_tokens_up", "log_tokens_down", "first_seen")
EDGE_FEATURES = ("token_weth", "token_stable", "token_other", "is_wrap", "log_amount_rel_tx", "amount_rel_token",
                 "subject_sign", "signed_log_amount", "order", "is_reverse")
PARAMS = dict(hidden=64, layers=3, lr=1e-3, weight_decay=1e-4, batch_size=128, max_epochs=60, patience=10,
              dropout=0.1)
VARIANTS = {"gnn_graph": "GNN (그래프만)", "gnn_feat": "GNN + 36개 특징"}
SINGLES = {"gbdt": "LightGBM", "logit": "로지스틱 회귀", **VARIANTS}
ENSEMBLES = {"ens_rank": "앙상블 1: 순위 평균 (GNN 그래프만 + LightGBM, 같은 비중)",
             "ens_weighted": "앙상블 2: 가중 순위 평균 (GNN 그래프만 + LightGBM, 비중은 학습 OOF 로 고름)",
             "ens_stack": "앙상블 3: 스태킹 (로지스틱 회귀 on OOF: GNN 그래프만·LightGBM·로지스틱 회귀)",
             "ens_rank_feat": "앙상블 4: 순위 평균 (GNN + 특징 + LightGBM, 같은 비중)"}
METHODS = {**SINGLES, **ENSEMBLES}
SHORT = {"gbdt": "LightGBM", "logit": "로지스틱", "gnn_graph": "GNN 그래프만", "gnn_feat": "GNN+특징",
         "ens_rank": "앙상블1 순위평균", "ens_weighted": "앙상블2 가중", "ens_stack": "앙상블3 스태킹",
         "ens_rank_feat": "앙상블4 GNN+특징 순위평균"}
SETS = ("all", "sender_control", "group_control")
EXPERIMENTS = {"A": dict(train="v1", truth="v2"), "B": dict(train="v2", truth="v3")}
# LightGBM experiment 1 as committed in HOLD_RANKER.md (set -> precision@100, AP), for the reproduction note.
HOLD_RANKER_REPORTED = {"all": (0.81, 0.682), "sender_control": (0.74, 0.517), "group_control": (0.67, 0.501)}
PUBLISHED_RANKING = "model/hold_ranking_v2.json"  # LightGBM's v2 hold ranking that people read before writing v3


# ------------------------------------------------------------------ graph (pure, tested offline)

def token_category(token):
    """0 = WETH, 1 = dollar stablecoin, 2 = other."""
    return 0 if token == WETH else 1 if token in STABLES else 2


def tx_graph(receipt):
    """Token-flow graph of one receipt. Returns dict(nodes, x, edge_index, edge_attr); lists only (no torch)."""
    c = classify_logs(receipt["logs"])
    eoa, to = receipt["from"].lower(), (receipt.get("to") or "").lower()
    subject = subject_of(receipt)
    # (log_index, token, from, to, amount, is_wrap)
    moves = [(t["log_index"], t["token"], t["sender"], t["recipient"], t["amount"], 0) for t in c["transfers"]]
    for w in c["wraps"]:
        a, b = (WETH, w["account"]) if w["kind"] == "deposit" else (w["account"], WETH)
        moves.append((w["log_index"], WETH, a, b, w["amount"], 1))
    moves.sort(key=lambda m: (m[0], m[2], m[3]))
    swap_emitters = {s["emitter"] for s in c["swap_logs"] + c["vault_swap_logs"]}
    nodes, index = [], {}

    def node(a):
        if a not in index:
            index[a] = len(nodes)
            nodes.append(a)
        return index[a]

    node(eoa)
    if to:
        node(to)
    for _, _, a, b, _, _ in moves:
        node(a), node(b)
    for log in sorted(c["swap_logs"] + c["vault_swap_logs"], key=lambda l: l["log_index"]):
        node(log["emitter"])
    tokens = {m[1] for m in moves}
    transfers = c["transfers"]
    indeg, outdeg = Counter(), Counter()
    for _, _, a, b, _, _ in moves:
        outdeg[a] += 1
        indeg[b] += 1
    n = len(nodes)
    x = []
    for i, a in enumerate(nodes):
        d = wrap_adjusted(net_deltas(transfers, {a}), c["wraps"], {a})
        x.append([float(a == eoa), float(bool(to) and a == to), float(a in subject), float(a in PUBLIC_ROUTERS),
                  float(a in ENTRYPOINTS), float(a in swap_emitters), float(a in tokens), float(a == ZERO),
                  float(a == WETH), math.log1p(indeg[a]), math.log1p(outdeg[a]),
                  math.log1p(sum(v > 0 for v in d.values())), math.log1p(sum(v < 0 for v in d.values())),
                  i / (n - 1) if n > 1 else 0.0])
    logs = [math.log1p(m[4]) for m in moves]
    top_log = max(logs, default=0.0) or 1.0
    top_token = defaultdict(int)
    for m in moves:
        top_token[m[1]] = max(top_token[m[1]], m[4])
    src, dst, attr = [], [], []
    k = len(moves)
    for j, (m, lg) in enumerate(zip(moves, logs)):
        _, token, a, b, amount, wrap = m
        cat = token_category(token)
        sign = (b in subject and a not in subject) - (a in subject and b not in subject)
        rel = lg / top_log
        base = [float(cat == 0), float(cat == 1), float(cat == 2), float(wrap), rel,
                amount / top_token[token] if top_token[token] else 0.0, float(sign), sign * rel,
                j / (k - 1) if k > 1 else 0.0]
        for s, d, rev in ((index[a], index[b], 0.0), (index[b], index[a], 1.0)):
            src.append(s), dst.append(d), attr.append(base + [rev])
    return {"nodes": nodes, "x": x, "edge_index": [src, dst], "edge_attr": attr}


def ranks01(v):
    """Normalised rank 0 (lowest) .. 1 (highest); ties share their mean rank."""
    import numpy as np
    from scipy.stats import rankdata
    n = len(v)
    return np.full(n, 0.5) if n < 2 else (rankdata(np.asarray(v, dtype=float)) - 1) / (n - 1)


def rank_average(a, b, w=0.5):
    """w * rank(a) + (1 - w) * rank(b), ranks normalised to 0..1 over the given rows."""
    return [float(x) for x in w * ranks01(a) + (1 - w) * ranks01(b)]


WEIGHTS = tuple(i / 10 for i in range(11))


def choose_weight(a_oof, b_oof, y, weights=WEIGHTS):
    """Weight of `a` in the rank average with the best average precision on out-of-fold training scores only
    (ties: the weight closest to 0.5, then the smaller). Returns (weight, AP per weight)."""
    from sklearn.metrics import average_precision_score
    aps = {w: float(average_precision_score(y, rank_average(a_oof, b_oof, w))) for w in weights}
    best = max(aps.values())
    w = min((w for w, v in aps.items() if v >= best - 1e-12), key=lambda w: (abs(w - 0.5), w))
    return w, {str(k): round(v, 4) for k, v in aps.items()}


def _logit_p(p):
    import numpy as np
    p = np.clip(np.asarray(p, dtype=float), 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


def stack(oof, y, holds, seed=0):
    """Logistic regression on the logit of the base models' out-of-fold training scores, applied to their hold
    scores. oof/holds: name -> list (same names). Returns (scores, coefficients)."""
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    names = sorted(oof)
    A = np.column_stack([_logit_p(oof[n]) for n in names])
    H = np.column_stack([_logit_p(holds[n]) for n in names])
    m = LogisticRegression(C=1.0, max_iter=5000, random_state=seed).fit(A, np.asarray(y))
    return [float(v) for v in m.predict_proba(H)[:, 1]], {
        "intercept": round(float(m.intercept_[0]), 4), **{n: round(float(c), 4) for n, c in zip(names, m.coef_[0])}}


def oof_sklearn(X, y, fold, method, make_gbdt, seed=0):
    """Out-of-fold probabilities of hold_ranker's LightGBM / logistic regression on the sender folds."""
    out = [None] * len(y)
    for k in sorted(set(fold)):
        tr = [i for i, f in enumerate(fold) if f != k]
        te = [i for i, f in enumerate(fold) if f == k]
        for i, p in zip(te, hr.fit_scores([X[i] for i in tr], [y[i] for i in tr], [X[i] for i in te], method, seed,
                                          make_gbdt)):
            out[i] = p
    return out


def sender_folds(y, senders, n_folds=N_FOLDS, seed=0):
    """Fold per training row; a sender never spans two folds (StratifiedGroupKFold, fixed seed)."""
    from sklearn.model_selection import StratifiedGroupKFold
    fold = [None] * len(y)
    for k, (_, test) in enumerate(StratifiedGroupKFold(n_folds, shuffle=True, random_state=seed).split(y, y, senders)):
        for i in test:
            fold[i] = k
    return fold


def control_subsets(rows, hold, version):
    """hold_ranker.control_subsets with the training version as a parameter (A: v1, which is hold_ranker's own)."""
    senders = [rows[i]["sender"] for i in hold]
    seen_s = {r["sender"] for r in rows if r[version] == hr.POSITIVE}
    gof, _ = hr.call_groups(rows)
    seen_g = {gof[r["sender"]] for r in rows if r[version] == hr.POSITIVE}
    local = list(range(len(hold)))
    subsets = {"all": local, "sender_control": hr.exclude_seen(local, senders, seen_s),
               "group_control": hr.exclude_seen(local, [gof[s] for s in senders], seen_g)}
    info = {k: {"n": len(v)} for k, v in subsets.items()}
    info["sender_control"]["removed_senders"] = len(seen_s)
    info["group_control"]["removed_groups"] = len(seen_g)
    info["controls_identical"] = subsets["sender_control"] == subsets["group_control"]
    return subsets, info


# ------------------------------------------------------------------ model (torch)

def to_data(g, feats=None, y=0.0):
    import torch
    from torch_geometric.data import Data
    d = Data(x=torch.tensor(g["x"], dtype=torch.float32),
             edge_index=torch.tensor(g["edge_index"], dtype=torch.long).reshape(2, -1),
             edge_attr=torch.tensor(g["edge_attr"], dtype=torch.float32).reshape(-1, len(EDGE_FEATURES)),
             y=torch.tensor([float(y)]))
    if feats is not None:
        d.f = torch.tensor([feats], dtype=torch.float32)
    return d


def make_net(n_feats=0, p=PARAMS):
    import torch
    from torch import nn
    from torch_geometric.nn import GINEConv, global_max_pool, global_mean_pool

    class Net(nn.Module):
        def __init__(self):
            super().__init__()
            h = p["hidden"]
            self.enc = nn.Linear(len(NODE_FEATURES), h)
            self.convs = nn.ModuleList(
                GINEConv(nn.Sequential(nn.Linear(h, h), nn.ReLU(), nn.Linear(h, h)), edge_dim=len(EDGE_FEATURES))
                for _ in range(p["layers"]))
            self.norms = nn.ModuleList(nn.LayerNorm(h) for _ in range(p["layers"]))
            self.head = nn.Sequential(nn.Linear(2 * h + n_feats, h), nn.ReLU(), nn.Dropout(p["dropout"]),
                                      nn.Linear(h, 1))

        def forward(self, b):
            z = self.enc(b.x)
            for conv, norm in zip(self.convs, self.norms):
                z = z + torch.relu(norm(conv(z, b.edge_index, b.edge_attr)))
            g = torch.cat([global_mean_pool(z, b.batch), global_max_pool(z, b.batch)], 1)
            if n_feats:
                g = torch.cat([g, b.f], 1)
            return self.head(g).squeeze(-1)

    return Net()


def _predict(model, data, batch_size):
    import torch
    from torch_geometric.loader import DataLoader
    model.eval()
    out = []
    with torch.no_grad():
        for b in DataLoader(data, batch_size=batch_size, shuffle=False):
            out.append(torch.sigmoid(model(b)))
    return torch.cat(out).tolist() if out else []


def train_seed(job):
    """One seed: train on the rows outside fold `seed`, early-stop on that fold's AP, score the evaluation graphs."""
    import numpy as np
    import torch
    from sklearn.metrics import average_precision_score
    from torch_geometric.loader import DataLoader
    seed, graphs, feats, y, fold, eval_graphs, eval_feats, p = (job[k] for k in (
        "seed", "graphs", "feats", "y", "fold", "eval_graphs", "eval_feats", "params"))
    torch.set_num_threads(job.get("threads", 1))
    torch.manual_seed(seed)
    np.random.seed(seed)
    gen = torch.Generator().manual_seed(seed)
    use = feats is not None
    tr = [i for i, f in enumerate(fold) if f != seed % N_FOLDS]
    va = [i for i, f in enumerate(fold) if f == seed % N_FOLDS]
    if use:  # standardise on this seed's training rows only
        F = np.asarray(feats, dtype=np.float64)
        mu, sd = F[tr].mean(0), F[tr].std(0)
        sd[sd == 0] = 1.0
        norm = lambda rows: ((np.asarray(rows, dtype=np.float64) - mu) / sd).tolist()
        feats, eval_feats = norm(feats), norm(eval_feats)
    data = [to_data(g, feats[i] if use else None, y[i]) for i, g in enumerate(graphs)]
    ev = [to_data(g, eval_feats[i] if use else None) for i, g in enumerate(eval_graphs)]
    ytr = [y[i] for i in tr]
    pos = sum(ytr)
    model = make_net(len(FEATURE_NAMES) if use else 0, p)
    opt = torch.optim.Adam(model.parameters(), lr=p["lr"], weight_decay=p["weight_decay"])
    loss_fn = torch.nn.BCEWithLogitsLoss(pos_weight=torch.tensor((len(ytr) - pos) / max(pos, 1)))
    loader = DataLoader([data[i] for i in tr], batch_size=p["batch_size"], shuffle=True, generator=gen)
    yva = [y[i] for i in va]
    best, best_state, best_epoch, wait, curve = -1.0, None, 0, 0, []
    for epoch in range(1, p["max_epochs"] + 1):
        model.train()
        for b in loader:
            opt.zero_grad()
            loss_fn(model(b), b.y).backward()
            opt.step()
        ap = float(average_precision_score(yva, _predict(model, [data[i] for i in va], 512))) if sum(yva) else 0.0
        curve.append(round(ap, 4))
        if ap > best + 1e-6:
            best, best_epoch, wait = ap, epoch, 0
            best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
        else:
            wait += 1
            if wait >= p["patience"]:
                break
    model.load_state_dict(best_state)
    return {"seed": seed, "scores": _predict(model, ev, 512), "val_index": va,
            "val_scores": _predict(model, [data[i] for i in va], 512), "best_epoch": best_epoch, "val_ap": round(best, 4),
            "val_rows": len(va), "val_positives": int(sum(yva)), "val_senders": None, "epochs_run": len(curve),
            "val_curve": curve}


def gnn_scores(graphs, feats, y, fold, senders, eval_graphs, eval_feats, workers=5, seeds=SEEDS, params=PARAMS):
    """Mean probability of the seeds' models per evaluation graph, out-of-fold training scores (each training row
    scored by the seed that held its fold out; that seed also early-stopped on it), per-seed scores and info."""
    jobs = [dict(seed=s, graphs=graphs, feats=feats, y=y, fold=fold, eval_graphs=eval_graphs, eval_feats=eval_feats,
                 params=params) for s in seeds]
    if workers > 1:
        from concurrent.futures import ProcessPoolExecutor
        import multiprocessing as mp
        with ProcessPoolExecutor(min(workers, len(jobs)), mp_context=mp.get_context("spawn")) as ex:
            runs = list(ex.map(train_seed, jobs))
    else:
        runs = [train_seed(j) for j in jobs]
    for r in runs:
        r["val_senders"] = len({senders[i] for i, f in enumerate(fold) if f == r["seed"] % N_FOLDS})
    mean = [sum(r["scores"][j] for r in runs) / len(runs) for j in range(len(eval_graphs))]
    oof = [None] * len(y)
    for r in runs:
        for i, v in zip(r["val_index"], r["val_scores"]):
            oof[i] = v
    return mean, oof, runs


# ------------------------------------------------------------------ experiments

def experiment(rows, graphs, X, name, make_gbdt, workers):
    """One experiment. Everything fitted (models, ensemble weight, stacker) sees only the training version's labels
    on training rows; the later version is read only as `truth` for the evaluation."""
    tv, ev = EXPERIMENTS[name]["train"], EXPERIMENTS[name]["truth"]
    t0 = time.time()
    train, y, hold, counts = hr.weak_labels([r[tv] for r in rows])
    keys = [rows[i]["tx_hash"] for i in hold]
    truth = [rows[i][ev] == hr.POSITIVE for i in hold]
    senders = [rows[i]["sender"] for i in hold]
    subsets, info = control_subsets(rows, hold, tv)
    if tv == "v1":  # experiment A must use hold_ranker's own evaluation sets
        assert subsets == hr.control_subsets(rows, hold)[0]
    Xtr, Xev = [X[i] for i in train], [X[i] for i in hold]
    tr_senders = [rows[i]["sender"] for i in train]
    fold = sender_folds(y, tr_senders)
    scores, oof, timing, runs = {}, {}, {}, {}
    t = time.time()
    for m in ("gbdt", "logit"):
        scores[m] = hr.fit_scores(Xtr, y, Xev, m, hr.SEED, make_gbdt)
        oof[m] = oof_sklearn(Xtr, y, fold, m, make_gbdt)
    timing["gbdt_logit"] = round(time.time() - t, 1)
    for v in VARIANTS:
        t = time.time()
        use = v == "gnn_feat"
        scores[v], oof[v], runs[v] = gnn_scores([graphs[i] for i in train], Xtr if use else None, y, fold, tr_senders,
                                                [graphs[i] for i in hold], Xev if use else None, workers)
        timing[v] = round(time.time() - t, 1)
    from sklearn.metrics import average_precision_score
    oof_ap = {m: round(float(average_precision_score(y, oof[m])), 4) for m in oof}
    scores["ens_rank"] = rank_average(scores["gnn_graph"], scores["gbdt"])
    weight, weight_ap = choose_weight(oof["gnn_graph"], oof["gbdt"], y)
    scores["ens_weighted"] = rank_average(scores["gnn_graph"], scores["gbdt"], weight)
    base = ("gnn_graph", "gbdt", "logit")
    scores["ens_stack"], coef = stack({m: oof[m] for m in base}, y, {m: scores[m] for m in base})
    stack_oof = stack_oof_ap(oof, y, fold, base)
    scores["ens_rank_feat"] = rank_average(scores["gnn_feat"], scores["gbdt"])
    t = time.time()
    results = {m: hr.evaluate(scores[m], keys, truth, senders, subsets) for m in METHODS}
    diffs = {f"{m}-gbdt": hr.compare_pair(scores["gbdt"], scores[m], keys, truth, senders, subsets)
             for m in METHODS if m != "gbdt"}
    diffs["gnn_feat-gnn_graph"] = hr.compare_pair(scores["gnn_graph"], scores["gnn_feat"], keys, truth, senders,
                                                  subsets)
    # Best single model per evaluation set, picked on that set's own AP (favours the single model).
    best_single = {s: max(SINGLES, key=lambda m: results[m][s]["ap"] or -1) for s in SETS}
    vs_best = {}
    for e in ENSEMBLES:
        vs_best[e] = {}
        for s in SETS:
            b = best_single[s]
            d = hr.compare_pair(scores[b], scores[e], keys, truth, senders, {s: subsets[s]})[s]
            vs_best[e][s] = {"best_single": b, "difference": d}
    seed_ap = {}
    for v in VARIANTS:
        seed_ap[v] = {}
        for r in runs[v]:
            rel = [int(truth[j]) for j in hr.rank_order(r["scores"], keys)]
            seed_ap[v][str(r["seed"])] = hr._r(hr.average_precision(rel))
    topk = {}
    for m in METHODS:
        topk[m] = {}
        for s, idx in subsets.items():
            order = hr.rank_order([scores[m][i] for i in idx], [keys[i] for i in idx])
            k = sum(truth[i] for i in idx)
            topk[m][s] = [sum(truth[idx[j]] for j in order[:k]), k]
    tops = {m: set(hr.rank_order(scores[m], keys)[:100]) for m in METHODS}
    overlap = {f"{a}&{b}": len(tops[a] & tops[b]) for a in SINGLES for b in SINGLES if a < b}
    timing["evaluation"] = round(time.time() - t, 1)
    timing["total"] = round(time.time() - t0, 1)
    pos_senders = {rows[i]["sender"] for i in train if rows[i][tv] == hr.POSITIVE}
    return {"train_version": tv, "truth_version": ev, "train": counts, "eval_sets": info,
            "positive_train_senders": len(pos_senders),
            "folds": {"rows": dict(Counter(fold)), "positives": dict(Counter(f for f, v in zip(fold, y) if v)),
                      "positive_senders": {str(k): len({tr_senders[i] for i, f in enumerate(fold) if f == k and y[i]})
                                           for k in range(N_FOLDS)}},
            "oof_ap": oof_ap, "ensemble_weight": {"gnn_graph": weight, "gbdt": round(1 - weight, 2),
                                                  "oof_ap_by_weight": weight_ap},
            "stack_coefficients": coef, "stack_oof_ap": stack_oof,
            "results": results, "top_k": topk, "differences": diffs, "best_single": best_single,
            "ensemble_vs_best_single": vs_best, "seed_ap_all": seed_ap,
            "seed_runs": {v: [{k: r[k] for k in r if k not in ("scores", "val_scores", "val_index")} for r in runs[v]]
                          for v in VARIANTS},
            "top100_overlap": overlap, "seconds": timing}, \
        {"keys": keys, "senders": senders, "truth": truth, "scores": scores}


def stack_oof_ap(oof, y, fold, base):
    """AP of the stacker itself, cross-validated on the same folds over the OOF scores (training rows only)."""
    from sklearn.metrics import average_precision_score
    out = [None] * len(y)
    for k in sorted(set(fold)):
        tr = [i for i, f in enumerate(fold) if f != k]
        te = [i for i, f in enumerate(fold) if f == k]
        sc, _ = stack({m: [oof[m][i] for i in tr] for m in base}, [y[i] for i in tr], {m: [oof[m][i] for i in te]
                                                                                       for m in base})
        for i, v in zip(te, sc):
            out[i] = v
    return round(float(average_precision_score(y, out)), 4)


def load_rows(data):
    """hold_ranker rows (v1, v2) with the v3 status added; v3 must hold exactly the same transactions."""
    rows, n_files, extra = hr.load_rows(data)
    v3 = {e["tx_hash"].lower(): e["status"]
          for e in json.loads((Path(data) / RUNS["v3"]).read_text(encoding="utf-8"))["episodes"]}
    assert set(v3) == {r["tx_hash"] for r in rows}, "v3 거래 집합이 v1·v2 와 다르다"
    for r in rows:
        r["v3"] = v3[r["tx_hash"]]
    return rows, n_files, extra


def run(data, workers=5):
    t0 = time.time()
    data = Path(data)
    rows, n_files, extra = load_rows(data)
    counts = hr.count_check(rows, n_files)
    counts["v3_statuses"] = dict(Counter(r["v3"] for r in rows))
    counts["v2_to_v3"] = {f"{a}->{b}": n for (a, b), n in sorted(Counter((r["v2"], r["v3"]) for r in rows).items())}
    rc, missing = hr.load_receipts(data, [r["tx_hash"] for r in rows])
    if missing:
        raise SystemExit(f"영수증 캐시에 없음 {len(missing)}건 (예: {mask_addr(missing[0])})")
    counts["receipts_found"], counts["receipts_missing"] = len(rc), 0
    pub = data / PUBLISHED_RANKING
    if pub.exists():  # only describes experiment B's positives; never an input of a model
        ranked = [r["tx_hash"] for r in json.loads(pub.read_text(encoding="utf-8"))["rows"]]
        pos = {r["tx_hash"] for r in rows if r["v2"] == hr.HOLD and r["v3"] == hr.POSITIVE}
        counts["published_ranking"] = {"positives": len(pos), "in_top100": len(pos & set(ranked[:100])),
                                        "in_top200": len(pos & set(ranked[:200])), "sha256": sha256_file(pub)}
    for r in rows:
        r["to"] = (rc[r["tx_hash"]].get("to") or "").lower()
    t = time.time()
    feats = [receipt_features(rc[r["tx_hash"]]) for r in rows]
    graphs = [tx_graph(rc[r["tx_hash"]]) for r in rows]
    X = matrix(feats)
    prep = round(time.time() - t, 1)
    sizes = [len(g["nodes"]) for g in graphs]
    edges = [len(g["edge_attr"]) // 2 for g in graphs]
    impl, make_gbdt = gbdt()
    out, ctx = {}, {}
    for name in EXPERIMENTS:
        out[name], ctx[name] = experiment(rows, graphs, X, name, make_gbdt, workers)
    import torch
    import torch_geometric
    inputs = {k: sha256_file(data / p) for k, p in RUNS.items()}
    result = {"version": VERSION, "network_requests": 0, "inputs_sha256": inputs, "counts": counts,
              "gbdt_implementation": impl, "gbdt_params": hr._params(impl), "gnn_params": PARAMS,
              "seeds": list(SEEDS), "folds": N_FOLDS, "node_features": list(NODE_FEATURES),
              "edge_features": list(EDGE_FEATURES), "stables": sorted(STABLES), "weights": list(WEIGHTS),
              "graph_stats": {"nodes_mean": round(sum(sizes) / len(sizes), 2), "nodes_max": max(sizes),
                              "edges_mean": round(sum(edges) / len(edges), 2), "edges_max": max(edges),
                              "no_edge_graphs": sum(e == 0 for e in edges)},
              "bootstrap": hr.BOOTSTRAP, "permutations": hr.PERMUTATIONS, "top_n": list(hr.TOP_N),
              "env": {"python": platform.python_version(), "torch": torch.__version__,
                      "torch_geometric": torch_geometric.__version__, "machine": platform.machine(),
                      "workers": workers},
              "seconds": {"prepare_features_and_graphs": prep}, "experiments": out}
    result["seconds"]["total"] = round(time.time() - t0, 1)
    return result, ctx


# ------------------------------------------------------------------ report

pct, num, ci, pval = hr.pct, hr.num, hr.ci, hr.pval


def diff_text(c):
    if not c:
        return "-"
    return "0 보다 큼" if c[0] > 0 else "0 보다 작음" if c[1] < 0 else "0 포함 → 차이 없음"


def p100(block):
    return {x["n"]: x for x in block["top_n"]}[100]["precision"]


def table(e, methods):
    L = ["| 방법 · 평가 집합 | 보류 | 양성 (비율) | precision@100 | 상위 K 에 담은 수 (K = 양성 수) | AP [95%] | AP 기준선 | "
         "AP 순열 p |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
    for s in SETS:
        for m in methods:
            b = e["results"][m][s]
            hits, k = e["top_k"][m][s]
            L.append(f"| {SHORT[m]} · {s} | {b['n']:,} | {b['positives']} ({pct(b['random_precision'])}) | "
                     f"{pct(p100(b))} | {hits}/{k} | {num(b['ap'])} {ci((b['bootstrap'] or {}).get('ap'))} | "
                     f"{num(b['ap_random_baseline'])} | {pval((b['ap_permutation'] or {}).get('p_value'))} |")
    return L


def diff_table(e):
    L = ["| 비교 · 평가 집합 | AP 차이 [95%] | 판정 | precision@100 차이 [95%] |", "| --- | --- | --- | --- |"]
    names = {f"{m}-gbdt": f"{SHORT[m]} − LightGBM" for m in METHODS if m != "gbdt"}
    names["gnn_feat-gnn_graph"] = "GNN+특징 − GNN 그래프만"
    for key, label in names.items():
        b, a = key.split("-")
        for s in SETS:
            d = e["differences"][key][s] or {}
            ra, rb = e["results"][a][s], e["results"][b][s]
            L.append(f"| {label} · {s} | {num(rb['ap'] - ra['ap'])} {ci(d.get('ap'))} | {diff_text(d.get('ap'))} | "
                     f"{num(p100(rb) - p100(ra))} {ci(d.get('precision@100'))} |")
    return L


def best_table(e):
    L = ["| 앙상블 · 평가 집합 | 그 집합의 최고 단일 모델 (AP) | 앙상블 AP | AP 차이 (앙상블 − 최고 단일) [95%] | 판정 |",
         "| --- | --- | --- | --- | --- |"]
    for m in ENSEMBLES:
        for s in SETS:
            v = e["ensemble_vs_best_single"][m][s]
            b = v["best_single"]
            d = (v["difference"] or {}).get("ap")
            ea, ba = e["results"][m][s]["ap"], e["results"][b][s]["ap"]
            L.append(f"| {SHORT[m]} · {s} | {SHORT[b]} ({num(ba)}) | {num(ea)} | {num(ea - ba)} {ci(d)} | "
                     f"{diff_text(d)} |")
    return L


def tally(ex, key_of, methods):
    up, down, zero = [], [], []
    for name in EXPERIMENTS:
        for m in methods:
            for s in SETS:
                d = key_of(ex[name], m, s)
                tag = f"{name}·{SHORT[m]}·{s}"
                (up if d and d[0] > 0 else down if d and d[1] < 0 else zero).append(tag)
    return up, down, zero


def tally_text(up, down, zero):
    return (f"95% 구간이 0 보다 큰 것 {len(up)}개({', '.join(up) or '없음'}), 0 보다 작은 것 {len(down)}개"
            f"({', '.join(down) or '없음'}), 0 을 포함하는 것 {len(zero)}개")


def conclusions(res):
    """Plain conclusion bullets, each derived from the stored intervals."""
    ex = res["experiments"]
    out = []
    for name in EXPERIMENTS:
        e = ex[name]
        sides = {}
        for m in METHODS:
            if m == "gbdt":
                continue
            for s in SETS:
                d = (e["differences"][f"{m}-gbdt"][s] or {}).get("ap")
                sides.setdefault(m, []).append("+" if d and d[0] > 0 else "-" if d and d[1] < 0 else "0")
        say = lambda m: ("세 집합 모두 차이 없음" if sides[m] == ["0"] * 3 else
                         "세 집합 모두 LightGBM 보다 낮음" if sides[m] == ["-"] * 3 else
                         "세 집합 모두 LightGBM 보다 높음" if sides[m] == ["+"] * 3 else
                         ", ".join(f"{s} {'높음' if x == '+' else '낮음' if x == '-' else '차이 없음'}"
                                   for s, x in zip(SETS, sides[m])))
        beat = [f"{SHORT[m]}·{s}" for m in ENSEMBLES for s in SETS
                if ((e["ensemble_vs_best_single"][m][s]["difference"] or {}).get("ap") or [0])[0] > 0]
        out.append(f"- **실험 {name}** — GNN 그래프만: {say('gnn_graph')}; GNN+특징: {say('gnn_feat')}; "
                   + "; ".join(f"{SHORT[m]}: {say(m)}" for m in ENSEMBLES)
                   + f". 앙상블이 그 집합의 최고 단일 모델보다 AP 95% 구간 기준으로 높은 경우: {', '.join(beat) or '없음'}.")
    out.append("- 읽는 법: 실험 A 에서 GNN 은 LightGBM 과 구별되지 않는다(점추정은 비슷하거나 조금 높고 구간이 넓다). 둘을 순위 "
               "평균하면 LightGBM 보다 AP 가 오르는 쪽으로 기울고, 보류 전체에서는 구간이 0 위에 있지만 통제판에서는 0 을 "
               "포함한다. 학습 OOF 로 맞춘 스태킹은 OOF 에서 가장 좋았던 로지스틱 회귀에 비중을 몰아 보류에서는 오히려 낮다.")
    pub = res["counts"].get("published_ranking")
    if pub:
        out.append(f"- 실험 B 는 공정한 비교가 아니다: v3 가 새로 통과시킨 v2 보류 {pub['positives']}건 중 {pub['in_top100']}건이 "
                   f"사람이 v3 규칙을 쓰기 전에 읽은 LightGBM v2 순위(`hold_ranking_v2.json`)의 상위 100 안에, "
                   f"{pub['in_top200']}건이 상위 200 안에 있다. B 에서 GNN 과 앙상블이 낮은 것은 이 순환 때문일 수 있어 "
                   "B 만으로 GNN 이 못하다고 결론 내리지 않는다.")
    return out


def write_report(res, path):
    ex = res["experiments"]
    L = []
    w = L.append
    w("# GNN 보류 우선순위 모델 시제품 (GNN hold ranker)")
    w("")
    w("**이 모델도 판정을 하지 않는다. 검증기가 보류한 거래를 사람이 볼 순서만 정한다.** 학습 라벨은 검증기 결과(통과 = 1, "
      "해당 없음 = 0)라는 약한 라벨이다. 여기 숫자는 \"다음 버전 검증기가 통과시킨 거래를 보류 목록에서 얼마나 앞에 놓았는가\"를 "
      "잰 것이고, 아비트라지 여부를 맞히는 능력을 잰 것이 아니다.")
    w("")
    w(f"코드: `data-pipeline/gnn_hold_ranker.py` (버전 `{res['version']}`). 결과: 레포 밖 `radius-data/model/gnn/results.json`, "
      "보류별 점수 `radius-data/model/gnn/scores.json` (전체 해시, gitignore 대상). 네트워크 요청 0건. 이 보고서는 "
      "`python3 data-pipeline/gnn_hold_ranker.py` 가 결과에서 그대로 만든다. 비교 대상 LightGBM·로지스틱 회귀는 같은 실행에서 "
      "`hold_ranker.fit_scores` 로 다시 학습했고, 평가 집합·지표·송신 주소 부트스트랩·순열 p·짝지은 차이는 모두 `hold_ranker` "
      "함수를 그대로 썼다.")
    w("")
    w("## 1. 요약")
    w("")
    names = {"A": "실험 A (v1 학습 → v1 보류 → v2 통과로 확인, 주 실험)", "B": "실험 B (v2 학습 → v2 보류 → v3 통과로 확인)"}
    for line in conclusions(res):
        w(line)
    w("")
    w("세부 수치:")
    w("")
    for name, title in names.items():
        e = ex[name]
        w(f"- {title}:")
        for s in SETS:
            r = e["results"]
            parts = [f"{SHORT[m]} {num(r[m][s]['ap'])}" for m in METHODS]
            dg = (e["differences"]["gnn_graph-gbdt"][s] or {}).get("ap")
            df = (e["differences"]["gnn_feat-gbdt"][s] or {}).get("ap")
            w(f"  - `{s}` AP: " + ", ".join(parts) + f". GNN 그래프만 − LightGBM {ci(dg)} ({diff_text(dg)}), "
              f"GNN+특징 − LightGBM {ci(df)} ({diff_text(df)}).")
    singles = tally(ex, lambda e, m, s: (e["differences"][f"{m}-gbdt"][s] or {}).get("ap"), ("gnn_graph", "gnn_feat"))
    w(f"- GNN 두 판 − LightGBM 의 AP 차이 12개(실험 2 × GNN 2 × 집합 3) 중 " + tally_text(*singles) + ".")
    ens = tally(ex, lambda e, m, s: (e["differences"][f"{m}-gbdt"][s] or {}).get("ap"), tuple(ENSEMBLES))
    w(f"- 앙상블 4종 − LightGBM 의 AP 차이 24개 중 " + tally_text(*ens) + ".")
    best = tally(ex, lambda e, m, s: (e["ensemble_vs_best_single"][m][s]["difference"] or {}).get("ap"), tuple(ENSEMBLES))
    w(f"- 앙상블 4종 − 그 집합의 최고 단일 모델(평가 결과를 보고 고른 것이라 단일 모델에 유리) AP 차이 24개 중 "
      + tally_text(*best) + ".")
    w(f"- 판정 규칙: 송신 주소 단위 짝지은 부트스트랩({res['bootstrap']}회) AP 차이의 95% 구간이 0 을 포함하면 "
      "\"차이 없음\"이다. 여러 비교를 함께 보므로 구간 하나하나를 독립된 증거로 읽지 않는다.")
    w(f"- 실행 시간: 전체 {res['seconds']['total']:.0f}초 (Apple {res['env']['machine']} CPU, 시드 5개를 프로세스 "
      f"{res['env']['workers']}개로 병렬). 자세한 것은 8절.")
    w("")
    w("## 2. 데이터와 평가 집합")
    w("")
    c = res["counts"]
    w(f"- 무작위 300개 주소의 거래 {c['read']['transactions']:,}건, 영수증 캐시에 모두 있음(없음 {c['receipts_missing']}건). "
      f"v1·v2 건수를 `HOLD_RANKER.md` 값과 대조했다(모두 일치: {'예' if all(c['match'].values()) else '**아니오**'}).")
    ga = res["experiments"]["A"]["results"]["gbdt"]
    w("- 같은 실행에서 다시 맞춘 LightGBM(실험 A)은 `HOLD_RANKER.md` 의 값과 조금 다르다: " + ", ".join(
        f"{s} precision@100 {pct(p100(ga[s]))}·AP {num(ga[s]['ap'])} (보고서 {pct(HOLD_RANKER_REPORTED[s][0])}·"
        f"{num(HOLD_RANKER_REPORTED[s][1])})" for s in SETS) + ". 학습·평가 행과 설정은 같고, `HOLD_RANKER.md` 를 만든 뒤 "
      "`direct_evidence.classify_logs` 가 바뀌어(로그 해석 추가) 36개 특징 값 일부가 달라진 것으로 본다(원인을 따로 "
      "분해하지는 않았다). 이 보고서의 비교는 모두 이 실행의 LightGBM 기준이다.")
    w("- v3 상태: " + ", ".join(f"`{k}` {v:,}" for k, v in sorted(c["v3_statuses"].items())) + ". v2 → v3 이동: "
      + ", ".join(f"`{k}` {v:,}" for k, v in c["v2_to_v3"].items()) + ".")
    for name in EXPERIMENTS:
        e = ex[name]
        info = e["eval_sets"]
        w(f"- 실험 {name}: 학습 {e['train_version']} 통과 {e['train']['positive']} = 1 (송신 주소 "
          f"{e['positive_train_senders']}개), 해당 없음 {e['train']['negative']:,} = 0. 평가: {e['train_version']} 보류 "
          f"{info['all']['n']:,}건, 양성 = {e['truth_version']} 통과 {e['results']['gbdt']['all']['positives']}건. "
          f"`sender_control` 은 송신 주소 {info['sender_control']['removed_senders']}개, `group_control` 은 묶음 "
          f"{info['group_control']['removed_groups']}개를 뺀다.")
    w("- 평가 집합은 `hold_ranker` 와 같다: `all` (보류 전체), `sender_control` (학습 버전에서 통과 거래가 있던 송신 주소의 "
      "보류를 뺌), `group_control` (학습 버전에서 통과 거래가 있던 송신자·호출 컨트랙트 연결 요소의 보류를 뺌). "
      "`group_control` 의 묶음은 `hold_ranker.call_groups` (영수증의 송신자·호출 컨트랙트 연결 요소)이고 "
      "`operator/graph.json` 의 확인 묶음이 아니다. 실험 A 의 세 집합이 `hold_ranker.control_subsets` 와 같은지 실행 중에 "
      "확인했다.")
    w("")
    w("## 3. 그래프와 모델")
    w("")
    gs = res["graph_stats"]
    w("- 거래 하나 = 그래프 하나. 영수증만 읽는다(`direct_evidence.classify_logs`, 36개 특징과 같은 전송·스왑·WETH 포장 추출).")
    w("- 노드: 송신 EOA, 호출 대상(`to`), ERC-20 Transfer 와 WETH 포장·풀기에 나온 주소, 스왑 이벤트를 낸 컨트랙트. "
      f"노드 특징 {len(res['node_features'])}개: " + ", ".join(f"`{n}`" for n in res["node_features"]) + ". "
      "`log_tokens_up/down` 은 그 주소의 토큰별 순증감(포장 반영)에서 늘고 준 토큰 수, `first_seen` 은 처음 나온 순서(0–1).")
    w("- 간선: Transfer 는 보낸 쪽 → 받은 쪽, 포장은 WETH 컨트랙트 → 계정, 풀기는 계정 → WETH 컨트랙트. 모든 간선을 뒤집은 것도 "
      f"넣고 `is_reverse` 로 표시한다. 간선 특징 {len(res['edge_features'])}개: " + ", ".join(f"`{n}`" for n in res["edge_features"])
      + ". 토큰 분류는 WETH / 달러 스테이블(USDC·USDbC·DAI·USDT) / 기타 세 가지. `log_amount_rel_tx` = log(1+수량)을 거래 안 "
      "최댓값으로 나눈 값, `amount_rel_token` = 같은 토큰 최대 수량 대비 비율, `subject_sign` = 송신자·호출 컨트랙트 쪽으로 "
      "들어오면 +1, 나가면 −1, `signed_log_amount` = 둘의 곱, `order` = 로그 순서(0–1).")
    w(f"- 그래프 크기: 노드 평균 {gs['nodes_mean']}개(최대 {gs['nodes_max']}), 간선(한 방향) 평균 {gs['edges_mean']}개(최대 "
      f"{gs['edges_max']}), 간선 없는 그래프 {gs['no_edge_graphs']:,}개.")
    p = res["gnn_params"]
    w(f"- 모델: 노드 인코더 → GINEConv {p['layers']}층(은닉 {p['hidden']}, 잔차 + LayerNorm) → 평균·최대 풀링 → MLP 머리"
      f"(dropout {p['dropout']}). BCE, pos_weight = 음성/양성. Adam lr {p['lr']}, weight decay {p['weight_decay']}, 배치 "
      f"{p['batch_size']}, 최대 {p['max_epochs']} 에폭, 인내 {p['patience']}. `GNN+특징` 은 풀링 결과에 36개 특징"
      "(`model_compare.matrix`, 시드마다 그 시드의 학습 행으로 표준화)을 이어 붙여 머리에 넣는다.")
    w(f"- 조기 종료와 OOF: 학습 행을 송신 주소로 묶어 {res['folds']}겹으로 나눈다(StratifiedGroupKFold, 고정 seed 0). 같은 "
      "송신 주소가 두 겹에 들어가지 않는다. 시드 s 는 s 번째 겹을 빼고 학습해 그 겹의 AP 가 가장 높은 에폭의 가중치를 쓴다. "
      "보류 점수는 시드 5개 확률의 평균이다. 각 시드는 학습 행의 약 80% 만 보고, LightGBM 은 100% 를 본다. 각 학습 행의 GNN OOF "
      "점수는 그 행의 겹을 뺀 시드의 예측이다(그 시드가 같은 겹으로 조기 종료했으므로 OOF 점수는 조금 낙관적이다).")
    w("- 누수 규칙: 그래프 함수의 입력은 영수증 하나뿐이다. 노드·간선 특징 이름에 검증기 출력 단어"
      f"({', '.join(hr.VERIFIER_WORDS)})가 없고, 영수증에 검증기 필드를 붙여도 그래프가 같다는 것을 "
      "`test_gnn_hold_ranker.py` 가 확인한다.")
    w("")
    w("## 4. 앙상블")
    w("")
    w("네 가지 모두 결과를 보기 전에 정했다. 가중치·스태킹 계수는 **학습 버전 라벨의 학습 행 OOF 점수로만** 맞췄다. 평가 보류와 "
      "다음 버전 검증기 결과, 검증기 상태·게이트·사유는 맞추는 데 쓰지 않았다.")
    w("")
    w("- 앙상블 1 `ens_rank`: GNN 그래프만과 LightGBM 의 보류 점수를 각각 0–1 순위로 바꿔 같은 비중으로 평균.")
    w(f"- 앙상블 2 `ens_weighted`: w × 순위(GNN 그래프만) + (1 − w) × 순위(LightGBM). w 는 {', '.join(map(str, res['weights']))} "
      "중 학습 행 OOF 점수(같은 송신 주소 겹)의 순위 평균 AP 가 가장 높은 값(같으면 0.5 에 가까운 값).")
    w("- 앙상블 3 `ens_stack`: 로지스틱 회귀(C=1)를 GNN 그래프만·LightGBM·로지스틱 회귀의 OOF 확률(logit 변환)에 학습하고, "
      "보류에는 세 모델의 보류 점수(GNN 은 시드 평균, 나머지는 전체 학습 행으로 다시 맞춘 모델)를 넣는다. OOF 와 보류 점수의 "
      "분포가 조금 다를 수 있다.")
    w("- 앙상블 4 `ens_rank_feat`: GNN+특징과 LightGBM 의 같은 비중 순위 평균.")
    w("- 순위는 보류 전체에서 매긴 뒤 통제판에서는 그 점수를 그대로 쓴다.")
    w("")
    w("| 실험 | 학습 행 OOF AP (LightGBM / 로지스틱 / GNN 그래프만 / GNN+특징) | 고른 w (GNN 비중) | w 별 OOF AP | "
      "스태킹 계수 (logit 입력) | 스태킹 자체의 OOF AP |")
    w("| --- | --- | --- | --- | --- | --- |")
    for name in EXPERIMENTS:
        e = ex[name]
        o = e["oof_ap"]
        wt = e["ensemble_weight"]
        co = e["stack_coefficients"]
        w(f"| {name} | {num(o['gbdt'])} / {num(o['logit'])} / {num(o['gnn_graph'])} / {num(o['gnn_feat'])} | "
          f"{wt['gnn_graph']} | " + ", ".join(f"{k}: {v}" for k, v in wt["oof_ap_by_weight"].items()) + " | "
          + ", ".join(f"{SHORT.get(k, k)} {v}" for k, v in co.items()) + f" | {num(e['stack_oof_ap'])} |")
    w("")
    for i, (name, title) in enumerate((("A", "실험 A: v1 로 학습, v1 보류를 v2 결과로 확인 (주 실험)"),
                                       ("B", "실험 B: v2 로 학습, v2 보류를 v3 결과로 확인")), 5):
        e = ex[name]
        w(f"## {i}. {title}")
        w("")
        if name == "B":
            pub = res["counts"].get("published_ranking") or {}
            if pub:
                w(f"**순환**: v3 통과 v2 보류 {pub['positives']}건 중 LightGBM v2 순위 상위 100 에 {pub['in_top100']}건, 상위 "
                  f"200 에 {pub['in_top200']}건." + (
                      f" `sender_control` 과 `group_control` 은 이 실험에서 같은 보류 {e['eval_sets']['sender_control']['n']:,}건이"
                      " 됐다(빠지는 송신 주소의 보류와 빠지는 묶음의 보류가 정확히 같다)."
                      if e["eval_sets"].get("controls_identical") else ""))
                w("")
            w("**주의**: v3 규칙 일부는 LightGBM 이 v2 보류에서 상위로 올린 거래를 사람이 읽고 만들었다(`HOLD_RANKER.md` 6절의 "
              "순위). 그래서 v3 통과는 LightGBM 상위와 겹치기 쉽고, 이 실험은 LightGBM(과 LightGBM 이 들어간 앙상블)에 유리할 "
              f"수 있다. 또 v2 보류 중 v3 에서 '해당 없음'으로 간 {res['counts']['v2_to_v3'].get('hold->not_arbitrage', 0):,}건은 "
              "여기서 음성으로 센다.")
            w("")
        w("송신 주소 단위 부트스트랩 1000회(점수는 고정, 평가 거래만 다시 뽑음)의 95% 구간과 무작위 순서 1000회 순열 p "
          "(최솟값 0.001).")
        w("")
        w(f"### {i}.1 단일 모델")
        w("")
        L.extend(table(e, SINGLES))
        w("")
        w(f"### {i}.2 앙상블")
        w("")
        L.extend(table(e, ENSEMBLES))
        w("")
        w(f"### {i}.3 LightGBM 과의 짝지은 차이")
        w("")
        L.extend(diff_table(e))
        w("")
        w(f"### {i}.4 앙상블 − 최고 단일 모델")
        w("")
        w("최고 단일 모델은 그 평가 집합에서 AP 가 가장 높은 단일 모델(LightGBM·로지스틱·GNN 두 판)이다. 평가 결과를 보고 고른 "
          "것이라 단일 모델 쪽에 유리한 비교다.")
        w("")
        L.extend(best_table(e))
        w("")
        w(f"### {i}.5 시드와 조기 종료")
        w("")
        w("시드별 AP (보류 전체, 시드 하나의 점수만으로 줄 세움): " + "; ".join(
            f"{VARIANTS[v]} " + ", ".join(f"{k}: {num(a)}" for k, a in e["seed_ap_all"][v].items()) for v in VARIANTS)
          + ". 위 표의 GNN 은 다섯 시드 확률의 평균이다.")
        w("")
        fp = e["folds"]
        w("검증 겹별 학습 행·양성·양성 송신 주소: " + ", ".join(
            f"겹 {k}: {fp['rows'][str(k)] if str(k) in fp['rows'] else fp['rows'][k]}행·양성 "
            f"{fp['positives'].get(str(k), fp['positives'].get(k, 0))}·주소 {fp['positive_senders'][str(k)]}"
            for k in range(res["folds"])) + ".")
        w("")
        for v in VARIANTS:
            w(f"- {VARIANTS[v]} (시드: 최고 검증 AP, 고른 에폭/돈 에폭): " + "; ".join(
                f"{r['seed']}: {num(r['val_ap'])}, {r['best_epoch']}/{r['epochs_run']}" for r in e["seed_runs"][v]))
        w("")
        w("상위 100건이 겹치는 수(단일 모델끼리): " + ", ".join(
            f"{SHORT[a]} & {SHORT[b]} {n}" for a, b, n in ((*k.split("&"), n) for k, n in e["top100_overlap"].items())) + ".")
        w("")
    w("## 7. 시도한 설정 (전부)")
    w("")
    w("- GNN 설정은 하나만 돌렸다(3절 값, 탐색 없음). 그래프만 / 그래프 + 36개 특징 두 판, 시드 0–4.")
    w("- LightGBM·로지스틱 회귀는 `hold_ranker` 와 같은 고정 설정(`model_compare.LGBM_PARAMS`, `LOGIT_PARAMS`), 시드 0. "
      "OOF 점수용으로 같은 송신 주소 겹에서 5번 더 맞췄다.")
    w("- 앙상블 4가지(4절). 처음 요청에는 순위 평균 하나만 있었고, 나머지 셋은 첫 실행 전에 요청이 바뀌어 더했다. 결과를 본 뒤 "
      "바꾼 설정은 없다.")
    w(f"- 상위 N: {', '.join(map(str, res['top_n']))} (`hold_ranker.TOP_N`, 자세한 값은 `results.json`). 표의 '상위 K' 는 "
      "K = 그 평가 집합의 양성 수.")
    w("")
    w("## 8. 실행 시간과 환경")
    w("")
    w(f"- 전체 {res['seconds']['total']:.0f}초. 특징·그래프 만들기 {res['seconds']['prepare_features_and_graphs']}초.")
    for name in EXPERIMENTS:
        s = ex[name]["seconds"]
        w(f"- 실험 {name}: LightGBM·로지스틱(전체 + OOF) {s['gbdt_logit']}초, GNN 그래프만 {s['gnn_graph']}초, GNN+특징 "
          f"{s['gnn_feat']}초, 평가(부트스트랩·순열) {s['evaluation']}초, 합 {s['total']}초.")
    env = res["env"]
    w(f"- Python {env['python']}, torch {env['torch']}, torch_geometric {env['torch_geometric']} (확장 휠 없이 순수 파이썬 "
      f"코어), {res['gbdt_implementation']}. CPU 만, 시드별 torch 스레드 1개.")
    w("")
    w("## 9. 한계")
    w("")
    w("- 양성은 다음 버전 검증기의 통과다. 사람 라벨이 없다. 다음 버전이 못 읽는 진짜 아비트라지는 앞에 와도 틀린 것으로 센다.")
    w("- 실험 A 의 학습 양성은 송신 주소 몇 개에 몰려 있다(2절). 송신 주소로 나눈 검증 겹에는 양성 주소가 한두 개뿐이라 "
      "조기 종료 에폭, OOF 점수, 그것으로 고른 앙상블 비중과 스태킹 계수가 그 몇 주소에 좌우된다.")
    w("- GNN 시드는 학습 행의 약 80% 로 학습하고, LightGBM 은 전부로 학습한다. GNN 에 불리한 쪽이다.")
    w("- GNN OOF 점수는 조기 종료에 쓴 겹의 예측이라 조금 낙관적이다. 앙상블 2·3 이 GNN 비중을 실제보다 크게 줄 수 있다.")
    w("- 부트스트랩은 평가 거래만 다시 뽑는다. 학습 표본의 흔들림은 구간에 들어 있지 않다(다섯 시드 평균이 일부를 줄인다).")
    w("- 영수증에는 거래의 ETH value 가 없어서 순수 ETH 이동(V4 의 네이티브 ETH 정산 포함)은 간선이 아니다.")
    w("- `GNN+특징` 과 LightGBM 의 차이는 모델 종류의 차이와 그래프의 몫이 섞여 있다. 같은 신경망 머리에 36개 특징만 넣은 판"
      "(그래프 없음)은 돌리지 않았다. 그래프의 몫은 `GNN+특징 − GNN 그래프만` 과 그래프만 판의 성적으로 간접적으로만 본다.")
    w("- 실험 B 는 LightGBM 에 유리할 수 있다(6절 주의).")
    w("- 하이퍼파라미터 탐색을 하지 않았다. 다른 설정에서는 결과가 달라질 수 있다.")
    w("")
    w("## 10. 재현")
    w("")
    w("```")
    w("python3 -m pip install torch_geometric   # torch 2.12 위, 확장 휠 없음")
    w("python3 data-pipeline/gnn_hold_ranker.py --data <radius-data>")
    w("python3 data-pipeline/gnn_hold_ranker.py --data <radius-data> --report-only   # 결과에서 보고서만 다시")
    w("python3 -m unittest discover -s data-pipeline -q")
    w("```")
    w("")
    w("입력 SHA-256: " + ", ".join(f"`{k}` `{v[:12]}…`" for k, v in res["inputs_sha256"].items()) + ".")
    text = "\n".join(L) + "\n"
    Path(path).write_text(text, encoding="utf-8")
    return text


# ------------------------------------------------------------------ main

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default=str(find_data(ROOT)), help="radius-data directory (default: nearest parent's)")
    ap.add_argument("--out", help="result folder (default <data>/model/gnn)")
    ap.add_argument("--report", default=str(ROOT / "data-pipeline" / "reports" / "GNN_HOLD_RANKER.md"),
                    help="markdown report; '-' to skip")
    ap.add_argument("--workers", type=int, default=5, help="processes for the seeds (1 = sequential)")
    ap.add_argument("--report-only", action="store_true", help="rewrite the report from <out>/results.json")
    args = ap.parse_args()
    data = Path(args.data)
    out = Path(args.out) if args.out else data / "model" / "gnn"
    if args.report_only:
        write_report(json.loads((out / "results.json").read_text(encoding="utf-8")), args.report)
        print(f"wrote {args.report}")
        return
    res, ctx = run(data, args.workers)
    out.mkdir(parents=True, exist_ok=True)
    (out / "results.json").write_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    scores = {name: [{"tx_hash": k, "sender": s, "positive": bool(t),
                      **{m: round(c["scores"][m][j], 8) for m in METHODS}}
                     for j, (k, s, t) in enumerate(zip(c["keys"], c["senders"], c["truth"]))]
              for name, c in ctx.items()}
    (out / "scores.json").write_text(json.dumps(
        {"version": VERSION, "note": "보류별 점수. 볼 순서를 정할 뿐 판정이 아니다. positive = 다음 버전 검증 통과.",
         "experiments": scores}, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {out / 'results.json'} and {out / 'scores.json'}")
    if args.report != "-":
        write_report(res, args.report)
        print(f"wrote {args.report}")
    for name, e in res["experiments"].items():
        for s in SETS:
            print(f"{name} {s}: " + " | ".join(
                f"{m} AP={e['results'][m][s]['ap']} P@100="
                f"{[x for x in e['results'][m][s]['top_n'] if x['n'] == 100][0]['precision']}" for m in METHODS))
    print(f"total {res['seconds']['total']}s network_requests=0")


if __name__ == "__main__":
    main()
