"""gnn_hold_ranker: token-flow graph of a tiny synthetic receipt, no verifier field in any input, seed determinism,
the ensemble helpers and the production ranking file's columns. Synthetic data only, no radius-data and no network.
Training tests skip when torch or torch_geometric cannot be imported; the rest needs neither."""
import copy
import importlib
import importlib.util
import inspect
import math
import unittest

import gnn_hold_ranker as g
import hold_ranker as hr
from direct_evidence import TRANSFER, WETH, WETH_DEPOSIT



def importable(*modules):
    """True when every module imports (an installed but broken torch / torch_geometric counts as missing)."""
    try:
        for m in modules:
            importlib.import_module(m)
        return True
    except Exception:  # ImportError, or a binary that fails while loading
        return False


HAS_TORCH = importable("torch", "torch_geometric", "numpy", "sklearn")
HAS_SKLEARN = all(importlib.util.find_spec(m) for m in ("numpy", "sklearn", "scipy"))
NEEDS_TORCH = unittest.skipUnless(HAS_TORCH, "torch / torch_geometric not installed")
NEEDS_SKLEARN = unittest.skipUnless(HAS_SKLEARN, "numpy / scikit-learn / scipy not installed")

EOA, BOT, POOL, TOKEN = "0x" + "e" * 40, "0x" + "b" * 40, "0x" + "c" * 40, "0x" + "d" * 40


def word(a):
    return "0x" + a[2:].rjust(64, "0")


def transfer(i, token, a, b, amount):
    return {"logIndex": hex(i), "address": token, "topics": [TRANSFER, word(a), word(b)], "data": "0x%064x" % amount}


def receipt():
    """EOA calls BOT; BOT wraps 5 WETH, pays it to POOL, gets 7 TOKEN back, and sends 1 TOKEN to the EOA."""
    return {"from": EOA, "to": BOT, "status": "0x1", "gasUsed": "0x5208", "effectiveGasPrice": "0x1",
            "transactionIndex": "0x3", "logs": [
                {"logIndex": "0x0", "address": WETH, "topics": [WETH_DEPOSIT, word(BOT)], "data": "0x%064x" % 5},
                transfer(1, WETH, BOT, POOL, 5),
                transfer(2, TOKEN, POOL, BOT, 7),
                transfer(3, TOKEN, BOT, EOA, 1)]}


class GraphTests(unittest.TestCase):
    def test_nodes_edges_and_features(self):
        gr = g.tx_graph(receipt())
        self.assertEqual(gr["nodes"], [EOA, BOT, WETH, POOL])  # the token contract only emits, it moves nothing
        self.assertEqual(len(gr["x"][0]), len(g.NODE_FEATURES))
        # 1 wrap + 3 transfers, each also reversed
        self.assertEqual(len(gr["edge_attr"]), 8)
        self.assertEqual(len(gr["edge_index"][0]), 8)
        self.assertTrue(all(len(a) == len(g.EDGE_FEATURES) for a in gr["edge_attr"]))
        f = dict(zip(g.NODE_FEATURES, gr["x"][0]))
        self.assertEqual((f["is_sender"], f["is_tx_to"], f["is_subject"]), (1.0, 0.0, 1.0))
        b = dict(zip(g.NODE_FEATURES, gr["x"][1]))
        self.assertEqual((b["is_sender"], b["is_tx_to"]), (0.0, 1.0))
        # BOT: +5 WETH (wrap) -5 WETH, +7 -1 TOKEN -> one token up, none down
        self.assertAlmostEqual(b["log_tokens_up"], math.log1p(1))
        self.assertEqual(b["log_tokens_down"], 0.0)

    def test_edge_direction_category_and_sign(self):
        gr = g.tx_graph(receipt())
        idx = {a: i for i, a in enumerate(gr["nodes"])}
        edges = {(s, d, a[-1]): dict(zip(g.EDGE_FEATURES, a)) for s, d, a in zip(*gr["edge_index"], gr["edge_attr"])}
        weth_out = edges[(idx[BOT], idx[POOL], 0.0)]
        self.assertEqual((weth_out["token_weth"], weth_out["subject_sign"], weth_out["is_wrap"]), (1.0, -1.0, 0.0))
        back = edges[(idx[POOL], idx[BOT], 1.0)]  # the reversed copy of the same edge
        self.assertEqual(back["subject_sign"], -1.0)
        token_in = edges[(idx[POOL], idx[BOT], 0.0)]
        self.assertEqual((token_in["token_other"], token_in["subject_sign"], token_in["amount_rel_token"]), (1.0, 1.0, 1.0))
        inside = edges[(idx[BOT], idx[EOA], 0.0)]  # BOT -> EOA stays inside the subject
        self.assertEqual(inside["subject_sign"], 0.0)
        self.assertAlmostEqual(inside["amount_rel_token"], 1 / 7)
        wrap = edges[(idx[WETH], idx[BOT], 0.0)]
        self.assertEqual((wrap["is_wrap"], wrap["order"]), (1.0, 0.0))
        self.assertEqual(edges[(idx[BOT], idx[EOA], 0.0)]["order"], 1.0)

    def test_receipt_without_logs(self):
        r = dict(receipt(), logs=[], to=None)
        gr = g.tx_graph(r)
        self.assertEqual(gr["nodes"], [EOA])
        self.assertEqual(gr["edge_attr"], [])

    def test_no_verifier_field_reaches_the_graph(self):
        # receipt + the transaction's native value (round 2); no verifier output
        self.assertEqual(list(inspect.signature(g.tx_graph).parameters), ["receipt", "value"])
        names = g.NODE_FEATURES + g.EDGE_FEATURES
        self.assertFalse([n for n in names if any(w in n for w in hr.VERIFIER_WORDS)])
        plain = g.tx_graph(receipt())
        tagged = copy.deepcopy(receipt())
        tagged.update(verdict="arbitrage_validated", gates={"net_profit": "met"}, reasons=["x"], label=1)
        for log in tagged["logs"]:
            log["status"] = "hold"
        self.assertEqual(g.tx_graph(tagged), plain)
        self.assertEqual(g.tx_graph(tagged, 3), g.tx_graph(receipt(), 3))


class NativeValueTests(unittest.TestCase):
    def test_value_none_is_round_one(self):
        self.assertTrue(all(len(a) == len(g.EDGE_FEATURES) for a in g.tx_graph(receipt())["edge_attr"]))

    def test_native_edge_from_sender_to_called_contract(self):
        gr = g.tx_graph(receipt(), 10)
        self.assertEqual(len(gr["edge_attr"]), 10)  # 4 moves + native, each also reversed
        self.assertTrue(all(len(a) == len(g.EDGE_FEATURES_R2) for a in gr["edge_attr"]))
        first = dict(zip(g.EDGE_FEATURES_R2, gr["edge_attr"][0]))
        idx = {a: i for i, a in enumerate(gr["nodes"])}
        self.assertEqual((gr["edge_index"][0][0], gr["edge_index"][1][0]), (idx[EOA], idx[BOT]))
        self.assertEqual((first["is_native"], first["token_weth"], first["order"], first["subject_sign"]),
                         (1.0, 1.0, 0.0, 0.0))
        self.assertEqual(sum(dict(zip(g.EDGE_FEATURES_R2, a))["is_native"] for a in gr["edge_attr"]), 2.0)

    def test_zero_value_and_contract_creation_add_no_edge(self):
        self.assertEqual(len(g.tx_graph(receipt(), 0)["edge_attr"]), 8)
        empty = dict(receipt(), logs=[])
        self.assertEqual(len(g.tx_graph(empty, 5)["edge_attr"]), 2)  # a plain ETH send is no longer edgeless
        self.assertEqual(g.tx_graph(dict(empty, to=None), 5)["edge_attr"], [])


class ExtraRowTests(unittest.TestCase):
    def test_random300_senders_and_hashes_never_train(self):
        import json
        import pathlib
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            d = pathlib.Path(tmp)
            eps = [dict(tx_hash="0xA1", eoa="0xS1", status=hr.POSITIVE),  # kept
                   dict(tx_hash="0xa2", eoa="0xR", status=hr.POSITIVE),   # random300 sender
                   dict(tx_hash="0xR1", eoa="0xS2", status=hr.NEGATIVE),  # random300 transaction
                   dict(tx_hash="0xa1", eoa="0xS1", status=hr.NEGATIVE)]  # repeated hash, first wins
            for _, path in g.EXTRA_RUNS["v1"][:2]:
                (d / path).parent.mkdir(parents=True, exist_ok=True)
                (d / path).write_text(json.dumps(dict(verifier="v", code_sha256="c", episodes=eps)))
            rows, info = g.extra_rows(d, "v1", {"0xr"}, {"0xr1"}, "c")
        self.assertEqual([(r["tx_hash"], r["status"]) for r in rows], [("0xa1", hr.POSITIVE)])
        self.assertEqual((info[0]["dropped_random300_sender"], info[0]["dropped_random300_tx"], info[0]["repeated"]),
                         (1, 1, 1))
        self.assertEqual(info[1]["repeated"], 4 - 2)  # second run: its rows repeat the first run's kept/same hashes
        self.assertFalse(info[2]["present"])


@NEEDS_SKLEARN
class EnsembleTests(unittest.TestCase):
    def test_rank_average_and_weight(self):
        a, b = [0.9, 0.1, 0.5], [0.1, 0.9, 0.5]
        self.assertEqual(g.rank_average(a, b), [0.5, 0.5, 0.5])
        self.assertEqual(g.rank_average(a, b, 1.0), [1.0, 0.0, 0.5])
        y = [1, 0, 0]
        w, aps = g.choose_weight(a, b, y)
        self.assertEqual(aps["1.0"], 1.0)
        self.assertGreater(w, 0.5)  # weight leans to the score that orders the training labels

    def test_folds_keep_senders_apart(self):
        y = [1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0, 1, 0, 0] * 2
        senders = [f"s{i // 3}" for i in range(len(y))]
        fold = g.sender_folds(y, senders)
        by = {}
        for s, f in zip(senders, fold):
            by.setdefault(s, set()).add(f)
        self.assertTrue(all(len(v) == 1 for v in by.values()))

    def test_control_subsets_match_hold_ranker_for_v1(self):
        rows = [dict(tx_hash=f"0x{i:02x}", sender=s, to=t, v1=st, v2=hr.HOLD)
                for i, (s, t, st) in enumerate([("0xa", "0xc1", hr.POSITIVE), ("0xa", "0xc1", hr.HOLD),
                                                ("0xb", "0xc1", hr.HOLD), ("0xd", "0xc2", hr.HOLD),
                                                ("0xd", "0xc2", hr.NEGATIVE)])]
        hold = [1, 2, 3]
        self.assertEqual(g.control_subsets(rows, hold, "v1")[0], hr.control_subsets(rows, hold)[0])
        changed = [dict(r, v2=hr.POSITIVE) for r in rows]  # the later version never changes the sets
        self.assertEqual(g.control_subsets(changed, hold, "v1")[0], g.control_subsets(rows, hold, "v1")[0])


@NEEDS_SKLEARN
class RankingDocTests(unittest.TestCase):
    def doc(self):
        detail = hr.hold_detail({"events": {}, "contract": BOT})
        holds = [dict(tx_hash=f"0x{i:064x}", sender=EOA, to=BOT, reasons=["net_profit:pending"], detail=detail)
                 for i in range(4)]
        scores = {"gnn": [0.9, 0.1, 0.5, 0.5], "gbdt": [0.8, 0.2, 0.9, 0.1], "logit": [0.3, 0.2, 0.1, 0.4]}
        return g.ranking_doc(holds, scores, {"version": g.RANK_VERSION, "train": {}, "model": "m",
                                             "code_sha256": {"gnn_hold_ranker.py": "x"}}), detail

    def test_rows_keep_the_v2_columns_and_add_the_components(self):
        doc, detail = self.doc()
        v2 = ("rank", "tx_hash", "sender", "to", "score", "logit_score", "logit_rank", "hold_reasons", *detail)
        self.assertEqual(g.V2_ROW_KEYS, v2)  # hold_ranker experiment 2 rows, in its order
        for r in doc["rows"]:
            self.assertEqual(tuple(r), g.V2_ROW_KEYS + g.COMPONENT_KEYS)
        for k in ("version", "train", "model", "note", "rows", "code_sha256"):
            self.assertIn(k, doc)
        self.assertIn("판정이 아니다", doc["note"])

    def test_rank_order_is_the_equal_weight_rank_average(self):
        doc, _ = self.doc()
        rows = doc["rows"]
        self.assertEqual([r["rank"] for r in rows], [1, 2, 3, 4])
        self.assertEqual([r["score"] for r in rows], sorted((r["score"] for r in rows), reverse=True))
        self.assertEqual(rows[0]["tx_hash"], f"0x{0:064x}")  # top in both components
        self.assertEqual(rows[-1]["tx_hash"], f"0x{1:064x}")  # bottom in both
        for col in ("gnn_rank", "gbdt_rank", "logit_rank"):
            self.assertEqual(sorted(r[col] for r in rows), [1, 2, 3, 4])
        top = {r["tx_hash"]: r for r in rows}[f"0x{2:064x}"]
        self.assertEqual(top["gbdt_rank"], 1)


@NEEDS_TORCH
class TrainingTests(unittest.TestCase):
    def job(self, feats=None):
        graphs, y, senders = [], [], []
        for i in range(24):
            r = receipt()
            if i % 3:
                r["logs"] = r["logs"][:2]  # negatives: wrap and pay, nothing back
            graphs.append(g.tx_graph(r))
            y.append(int(i % 3 == 0))
            senders.append(f"s{i // 2}")
        fold = g.sender_folds(y, senders)
        p = dict(g.PARAMS, hidden=8, layers=2, max_epochs=3, patience=2, batch_size=8)
        return dict(seed=0, graphs=graphs, feats=feats, y=y, fold=fold, eval_graphs=graphs[:5],
                    eval_feats=feats[:5] if feats else None, params=p)

    def test_same_seed_same_scores(self):
        a, b = g.train_seed(self.job()), g.train_seed(self.job())
        self.assertEqual(a["scores"], b["scores"])
        self.assertEqual(a["val_scores"], b["val_scores"])
        self.assertEqual(len(a["scores"]), 5)

    def test_features_only_head(self):
        feats = [[float(i % 3 == 0)] + [0.0] * (len(g.FEATURE_NAMES) - 1) for i in range(24)]
        job = dict(self.job(feats), kind="mlp")
        a, b = g.train_seed(job), g.train_seed(dict(job))
        self.assertEqual(a["scores"], b["scores"])

    def test_with_graph_level_features(self):
        feats = [[float(i % 3 == 0)] + [0.0] * (len(g.FEATURE_NAMES) - 1) for i in range(24)]
        r = g.train_seed(self.job(feats))
        self.assertEqual(len(r["scores"]), 5)
        self.assertTrue(all(0.0 <= s <= 1.0 for s in r["scores"]))


if __name__ == "__main__":
    unittest.main()
