"""gnn_hold_ranker: token-flow graph of a tiny synthetic receipt, no verifier field in any input, seed determinism and
the ensemble helpers. Synthetic data only, no radius-data and no network."""
import copy
import importlib.util
import inspect
import math
import unittest

import gnn_hold_ranker as g
import hold_ranker as hr
from direct_evidence import TRANSFER, WETH, WETH_DEPOSIT

HAS_TORCH = all(importlib.util.find_spec(m) for m in ("torch", "torch_geometric", "numpy", "sklearn"))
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
        self.assertEqual(list(inspect.signature(g.tx_graph).parameters), ["receipt"])
        names = g.NODE_FEATURES + g.EDGE_FEATURES
        self.assertFalse([n for n in names if any(w in n for w in hr.VERIFIER_WORDS)])
        plain = g.tx_graph(receipt())
        tagged = copy.deepcopy(receipt())
        tagged.update(verdict="arbitrage_validated", gates={"net_profit": "met"}, reasons=["x"], label=1)
        for log in tagged["logs"]:
            log["status"] = "hold"
        self.assertEqual(g.tx_graph(tagged), plain)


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

    def test_with_graph_level_features(self):
        feats = [[float(i % 3 == 0)] + [0.0] * (len(g.FEATURE_NAMES) - 1) for i in range(24)]
        r = g.train_seed(self.job(feats))
        self.assertEqual(len(r["scores"]), 5)
        self.assertTrue(all(0.0 <= s <= 1.0 for s in r["scores"]))


if __name__ == "__main__":
    unittest.main()
