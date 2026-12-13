"""mockup-data/direct_flows.json (거래별 흐름 그래프 자료)와 빌드가 나눈 site/flows/: 판정 결과와 같은 거래, 그래프 값의 모양,
비공개 주소(알려진 5개 등)가 공개 자료에 없음."""
import hashlib, importlib.util, json, pathlib, re, unittest
from collections import Counter

import review_items as ri

ROOT = pathlib.Path(__file__).resolve().parent.parent
FLOWS = ROOT / "mockup-data" / "direct_flows.json"
DE = ROOT / "mockup-data" / "direct_evidence.json"
SITE = ROOT / "site"
STATUSES = ("arbitrage_validated", "liquidation", "lp_redemption", "hold", "not_arbitrage")


def load_exporter():
    spec = importlib.util.spec_from_file_location("export_direct_flows", ROOT / "mockup-data" / "export_direct_flows.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


def find_root():
    for base in (ROOT, *ROOT.parents):
        if (base / "radius-data" / "direct_evidence" / "random300_v3" / "results.json").exists():
            return base / "radius-data"
    return None


def private_set(root):
    """공개 페이지에 전체로 나오면 안 되는 주소와 알려진 5개의 거래 해시."""
    public = {l.strip().lower() for l in (root / "random300" / "addresses.txt").read_text().splitlines() if l.strip()}
    hashes = set()
    for run in ("known_arb5", "known_arb5_v2", "known_arb5_v3"):
        f = root / "direct_evidence" / run / "results.json"
        if f.exists():
            hashes |= {e["tx_hash"].lower() for e in json.loads(f.read_text(encoding="utf-8"))["episodes"]}
    return ri.private_addresses(root) - public, hashes


class GraphShape(unittest.TestCase):
    def test_graph_of_keeps_only_what_the_graph_draws(self):
        ex = load_exporter()
        base = dict(status=1, sender="0xa", to="0xb", gas=dict(l2_wei="1", l1_wei="2", total_wei="3"), swaps=[], undecoded_swaps=[],
                    transfers=[], offledger=[], sender_net=[dict(token="0xt", raw="5")], notes=[], events={})
        self.assertIsNone(ex.graph_of(base))   # 그릴 것 없음
        moved = ex.graph_of(dict(base, transfers=[dict(i=1, token="0xt", sender="0xa", recipient="0xc", raw="5")]))
        self.assertEqual(set(moved), {"status", "sender", "to", "gas", "swaps", "undecoded_swaps", "transfers", "offledger"})
        self.assertEqual(moved["gas"], dict(total_wei="3"))
        swap = dict(i=2, kind="uniswap_v2", market="0xm", token_in="0xt", raw_in="5", token_out="0xu", raw_out="6")
        swapped = ex.graph_of(dict(base, swaps=[swap], transfers=[dict(i=1)]))
        self.assertEqual(set(swapped), {"status", "sender", "to", "gas", "swaps", "undecoded_swaps", "sender_net"})


@unittest.skipUnless(FLOWS.exists(), "direct_flows.json 없음")
class FlowsFile(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = FLOWS.read_text(encoding="utf-8")
        cls.data = json.loads(cls.text)
        cls.de = json.loads(DE.read_text(encoding="utf-8"))

    def test_exporter_unchanged_since_export(self):
        gen = self.data["meta"]["generator"]
        self.assertEqual(gen["sha256"], hashlib.sha256((ROOT / gen["file"]).read_bytes()).hexdigest(),
                         "export_direct_flows.py 가 direct_flows.json 생성 뒤 바뀜: python3 mockup-data/export_direct_flows.py")
        self.assertEqual(self.data["meta"]["source_sha256"], self.de["meta"]["source_sha256"])  # 같은 검증기 결과

    def test_same_transactions_as_the_verifier(self):
        self.assertEqual(set(self.data["addresses"]), set(self.de["addresses"]))
        total = {s: Counter() for s in STATUSES}
        for addr, x in self.data["addresses"].items():
            d = self.de["addresses"][addr]
            self.assertEqual(len(x["rows"]) + x["hidden"], d["transactions"], addr)
            got = Counter(r["verdict"] for r in x["rows"])
            for s in STATUSES:
                self.assertLessEqual(got[s], d["counts"][s], (addr, s))
            validated = {e["tx"] for e in d["episodes"] if e["status"] == "arbitrage_validated"}
            self.assertLessEqual({r["tx"] for r in x["rows"] if r["verdict"] == "arbitrage_validated"}, validated)
            blocks = [r["block"] for r in x["rows"]]
            self.assertEqual(blocks, sorted(blocks), addr)   # 블록·거래 순번 순 (deAddressSection 의 검증 거래와 같은 순서)
            for r in x["rows"]:
                total[r["verdict"]]["graph" if r["f"] else "empty"] += 1
        for s in STATUSES:
            c = self.data["meta"]["counts"][s]
            self.assertEqual(c.get("graph", 0), total[s]["graph"], s)
            self.assertEqual(c.get("empty", 0), total[s]["empty"], s)
            self.assertEqual(c["all"], self.de["random300"]["counts"][s], s)

    def test_rows_have_graph_values(self):
        for x in self.data["addresses"].values():
            for r in x["rows"]:
                self.assertRegex(r["tx"], r"^0x[0-9a-f]{64}$")
                if r["verdict"] == "arbitrage_validated":
                    self.assertTrue(r["cycle"]["legs"] and r["money"]["net_raw"] is not None, r["tx"])
                    self.assertGreater(int(r["money"]["net_raw"]), 0, r["tx"])   # 가스 뺀 순이익이 남아야 통과
                else:
                    self.assertIsNone(r["cycle"])
                    self.assertIsNone(r["money"])
                f = r["f"]
                if f is None:
                    continue
                self.assertTrue(f["swaps"] or f["undecoded_swaps"] or f.get("transfers") or f.get("offledger"), r["tx"])
                self.assertEqual("sender_net" in f, bool(f["swaps"]))
                self.assertEqual("transfers" in f, not f["swaps"])
                self.assertRegex(f["gas"]["total_wei"], r"^\d+$")

    def test_no_masked_or_private_addresses(self):
        self.assertNotIn("…", self.text)   # 비공개 주소가 나오는 거래는 해시째 뺐다 (가린 주소도 남지 않는다)
        root = find_root()
        if root:
            private, hashes = private_set(root)
            full = set(re.findall(r"0x[0-9a-f]{64}|0x[0-9a-f]{40}", self.text))
            self.assertFalse(full & private)
            self.assertFalse(full & hashes)


@unittest.skipUnless(FLOWS.exists() and find_root(), "원본 results.json 없음 (radius-data/ 는 레포 밖)")
class FlowsSource(unittest.TestCase):
    def test_equal_to_fresh_export(self):
        fresh = load_exporter().export(find_root(), exported_at="x")
        data = json.loads(FLOWS.read_text(encoding="utf-8"))
        data["meta"]["exported_at"] = "x"
        self.assertEqual(fresh, data)


@unittest.skipUnless((SITE / "flows").is_dir() and FLOWS.exists(), "site/flows 미빌드: bash deploy/build.sh 후 실행")
class SiteFlows(unittest.TestCase):
    def setUp(self):
        if (SITE / "index.html").stat().st_mtime < FLOWS.stat().st_mtime:
            self.skipTest("site/ 가 direct_flows.json 보다 오래됨: bash deploy/build.sh 후 실행")
        self.data = json.loads(FLOWS.read_text(encoding="utf-8"))
        html = (SITE / "index.html").read_text(encoding="utf-8")
        self.manifest = json.loads(re.search(r"const D = (\{.*?\});\n", html, re.S).group(1).replace("<\\/", "</"))["flows"]
        self.html = html

    def test_split_files_match_source_and_manifest(self):
        files = {p.stem: json.loads(p.read_text(encoding="utf-8")) for p in (SITE / "flows" / "a").glob("*.json")}
        self.assertEqual(set(files), set(self.data["addresses"]))
        for addr, x in self.data["addresses"].items():
            self.assertEqual(files[addr]["rows"], x["rows"])
            self.assertTrue(set(files[addr]["tokens"]) <= set(self.data["tokens"]))
        for st, L in self.manifest["lists"].items():
            rows = []
            for k in range(L["pages"]):
                rows += json.loads((SITE / "flows" / "ev" / f"{st}-{k}.json").read_text(encoding="utf-8"))["rows"]
            self.assertFalse((SITE / "flows" / "ev" / f"{st}-{L['pages']}.json").exists())
            self.assertEqual(len(rows), L["n"])
            self.assertEqual(L["n"], self.data["meta"]["counts"][st].get("graph", 0))
            self.assertTrue(all(r["verdict"] == st and r["f"] for r in rows))
            self.assertEqual([r["block"] for r in rows], sorted((r["block"] for r in rows), reverse=True))
        self.assertLess(len(self.html.encode()), 6_000_000)   # 그래프 자료는 페이지에 넣지 않는다

    def test_no_private_addresses_or_known5_hashes_on_the_site(self):
        root = find_root()
        if not root:
            self.skipTest("radius-data 없음")
        private, hashes = private_set(root)
        # 나눈 흐름 파일: 비공개 주소도, 알려진 5개의 거래도 없다 (가린 주소도 남지 않는다)
        for p in (SITE / "flows").rglob("*.json"):
            t = p.read_text(encoding="utf-8")
            full = {x.lower() for x in re.findall(r"0x[0-9a-fA-F]{64}|0x[0-9a-fA-F]{40}", t)}
            self.assertFalse(full & private, p.name)
            self.assertFalse(full & hashes, p.name)
            self.assertNotIn("…", t, p.name)
        # 페이지 전체: 알려진 5개의 거래 해시가 없다. (주소는 이 변경 전부터 screen_review.json 등에 공개 토큰·상대 주소 몇 개가
        # private_addresses 와 겹쳐 실려 있어 여기서 보지 않는다. 그래프로 더한 sandwich.json 은 test_sandwich 가 전체 주소 0개를 본다)
        self.assertFalse({x.lower() for x in re.findall(r"0x[0-9a-fA-F]{64}", self.html)} & hashes)


if __name__ == "__main__":
    unittest.main()
