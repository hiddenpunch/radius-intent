"""mockup-data/direct_evidence.json: 레포에 넣은 파일의 일관성과, 검증기 결과에서 다시 뽑은 값과의 일치."""
import hashlib, importlib.util, json, pathlib, re, unittest
from collections import Counter

ROOT = pathlib.Path(__file__).resolve().parent.parent
DE = ROOT / "mockup-data" / "direct_evidence.json"
SCREEN = ROOT / "mockup-data" / "screen_review.json"
SITE = ROOT / "site" / "index.html"
GATES = ["successful_execution", "distinct_markets", "same_asset_quantity", "complete_cash_flow",
         "net_profit", "price_gap_source", "alternatives"]


def load_exporter():
    spec = importlib.util.spec_from_file_location("export_direct_evidence", ROOT / "mockup-data" / "export_direct_evidence.py")
    mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
    return mod


def find_root():
    for base in (ROOT, *ROOT.parents):
        if (base / "radius-data" / "direct_evidence" / "random300_v3" / "results.json").exists():
            return base / "radius-data"
    return None


class DirectEvidenceFileTest(unittest.TestCase):
    """원본 없이도 돈다."""

    def setUp(self):
        self.data = json.loads(DE.read_text(encoding="utf-8"))
        self.screen = json.loads(SCREEN.read_text(encoding="utf-8"))

    def test_exporter_unchanged_since_export(self):
        gen = self.data["meta"]["generator"]
        self.assertEqual(gen["sha256"], hashlib.sha256((ROOT / gen["file"]).read_bytes()).hexdigest(),
                         "export_direct_evidence.py 가 direct_evidence.json 생성 뒤 바뀜: python3 mockup-data/export_direct_evidence.py")

    def test_addresses_match_screen_and_counts_add_up(self):
        self.assertEqual(set(self.data["addresses"]), {a["address"] for a in self.screen["addresses"]})
        total = Counter()
        for a in self.data["addresses"].values():
            self.assertEqual(sum(a["counts"].values()), a["transactions"])
            self.assertEqual(len(a["episodes"]), sum(a["counts"][s] for s in ("arbitrage_validated", "liquidation", "lp_redemption")))
            total.update(a["counts"])
        self.assertEqual(dict(total), self.data["random300"]["counts"])

    def test_screen_stage_follows_validated_episodes(self):
        by = {a["address"]: a for a in self.screen["addresses"]}
        for addr, x in self.data["addresses"].items():
            n = x["counts"]["arbitrage_validated"]
            if n == 0:
                self.assertFalse(by[addr]["group"].startswith("arbitrage"), addr)
            else:
                self.assertTrue(by[addr]["group"].startswith("arbitrage"), addr)
                self.assertEqual(by[addr]["direct_evidence"]["validated"], n, addr)

    def test_validated_episodes_have_all_seven_gates_met(self):
        for x in self.data["addresses"].values():
            for e in x["episodes"]:
                self.assertEqual([g["id"] for g in e["gates"]], GATES)
                if e["status"] == "arbitrage_validated":
                    self.assertEqual({g["status"] for g in e["gates"]}, {"met"}, e["tx"])
                    self.assertRegex(e["tx"], r"^0x[0-9a-f]{64}$")
                    self.assertGreaterEqual(len(e["cycle"]["markets"]), 2)

    def test_stage_changes_are_the_arbitrage_addresses(self):
        changed = {c["address"] for c in self.data["stage_changes"]}
        self.assertEqual(changed, {a["address"] for a in self.screen["addresses"] if a["group"].startswith("arbitrage")})
        for c in self.data["stage_changes"]:
            self.assertFalse(c["v6_group"].startswith("arbitrage"))

    def test_other_runs_are_masked(self):
        for run in self.data["runs"].values():
            for t in run["targets"]:
                self.assertRegex(t["label"], r"^\w+:0x[0-9a-f]{4}…[0-9a-f]{4}$")
            self.assertEqual(sum(t["transactions"] for t in run["targets"]), run["transactions"])
        text = DE.read_text(encoding="utf-8")
        # 알려진 5개·대조군 주소는 전체가 어디에도 없어야 한다 (무작위 300에 겹치는 주소는 이미 공개)
        public = set(self.data["addresses"])
        rd = find_root()
        if rd:
            for name in ("known_arb5", "controls", "known_arb5_v2", "controls_v2", "known_arb5_v3", "controls_v3"):
                res = json.loads((rd / "direct_evidence" / name / "results.json").read_text(encoding="utf-8"))
                for f in res["frames"]:
                    a = f["address"]
                    if a not in public:
                        self.assertNotIn(a, text, name)

    def test_size_is_small(self):
        # 검증 거래의 상세(거래당 약 2.6KB)를 모두 싣는다. v3 검증 639건에서 약 2.41MB, v1(검증 72건)은 600KB 미만이었다.
        self.assertLess(DE.stat().st_size, 2_500_000)

    def test_version_comparison(self):
        prev, moved = self.data["previous"], self.data["version_changes"]
        self.assertEqual(prev["verifier"], "direct-evidence-v2")
        self.assertEqual(self.data["meta"]["verifier"], "direct-evidence-v3")
        self.assertEqual(set(prev["runs"]), {"random300", "known_arb5", "controls"})
        for name, run in prev["runs"].items():
            self.assertEqual(sum(run["counts"].values()), run["transactions"], name)
        by = {a["address"]: a for a in self.screen["addresses"]}
        for c in moved:
            self.assertNotEqual(c["previous_group"], c["group"])
            self.assertEqual(by[c["address"]]["group"], c["group"])
            self.assertEqual(self.data["addresses"][c["address"]]["counts"]["arbitrage_validated"], c["validated"])
        self.assertIn("generic_market", self.data["meta"]["rules"])
        self.assertIn("aerodrome_pool_fee", self.data["meta"]["rules"])  # v3 규칙


@unittest.skipUnless(SITE.exists(), "site/ 미빌드: bash deploy/build.sh 후 실행")
class DirectEvidenceEmbeddedTest(unittest.TestCase):
    def test_embedded_verbatim(self):
        if SITE.stat().st_mtime < DE.stat().st_mtime:
            self.skipTest("site/가 direct_evidence.json보다 오래됨: bash deploy/build.sh 후 실행")
        m = re.search(r"const D = (\{.*?\});\n", SITE.read_text(encoding="utf-8"), re.S)
        data = json.loads(m.group(1).replace("<\\/", "</"))
        self.assertEqual(data["direct"], json.loads(DE.read_text(encoding="utf-8")))


@unittest.skipUnless(find_root(), "원본 results.json 없음 (radius-data/ 는 레포 밖)")
class DirectEvidenceSourceTest(unittest.TestCase):
    def test_export_reproduces_committed_file(self):
        committed = json.loads(DE.read_text(encoding="utf-8"))
        screen = json.loads(SCREEN.read_text(encoding="utf-8"))
        fresh = load_exporter().export(find_root(), screen, exported_at=committed["meta"]["exported_at"])
        self.assertEqual(fresh, committed, "원본이 바뀜: python3 mockup-data/export_direct_evidence.py 다시 실행")

    def test_validated_counts_equal_source_summary(self):
        res = json.loads((find_root() / "direct_evidence" / "random300_v3" / "results.json").read_text(encoding="utf-8"))
        committed = json.loads(DE.read_text(encoding="utf-8"))
        self.assertEqual(committed["random300"]["counts"]["arbitrage_validated"], res["summary"]["total"]["arbitrage_validated"])
        self.assertEqual(committed["meta"]["source_sha256"], hashlib.sha256(
            (find_root() / "direct_evidence" / "random300_v3" / "results.json").read_bytes()).hexdigest())


if __name__ == "__main__":
    unittest.main()
