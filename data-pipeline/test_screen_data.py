"""화면(site/index.html)에 실린 판정 사례·주소 검사 결과가 원본 JSON과 같은지 확인한다."""
import hashlib, importlib.util, json, pathlib, re, unittest
from collections import Counter

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = ROOT / "site" / "index.html"
RESULTS = ROOT / "data-pipeline" / "criteria_case_results.json"
SCREEN = ROOT / "mockup-data" / "screen_review.json"
SOURCE = "radius-data/random300/deliverables-v6/review_report.json"  # gitignore: 레포 밖 원본


def embedded_data(html):
    m = re.search(r"const D = (\{.*?\});\n", html, re.S)  # build_mockup.py는 JSON을 한 줄로 넣는다
    return json.loads(m.group(1).replace("<\\/", "</"))


@unittest.skipUnless(SITE.exists(), "site/ 미빌드: bash deploy/build.sh 후 실행")
class ScreenDataTest(unittest.TestCase):
    def test_screen_uses_results_verbatim(self):
        if SITE.stat().st_mtime < RESULTS.stat().st_mtime:
            self.skipTest("site/가 결과 JSON보다 오래됨: bash deploy/build.sh 후 실행")
        data = embedded_data(SITE.read_text(encoding="utf-8"))
        self.assertEqual(data["criteria"], json.loads(RESULTS.read_text(encoding="utf-8")))

    def test_screen_review_embedded_verbatim(self):
        if SITE.stat().st_mtime < SCREEN.stat().st_mtime:
            self.skipTest("site/가 screen_review.json보다 오래됨: bash deploy/build.sh 후 실행")
        data = embedded_data(SITE.read_text(encoding="utf-8"))
        self.assertEqual(data["screen"], json.loads(SCREEN.read_text(encoding="utf-8")))


class ScreenReviewFileTest(unittest.TestCase):
    """레포에 넣은 screen_review.json 자체의 일관성. 원본 없이도 돈다."""

    def setUp(self):
        self.data = json.loads(SCREEN.read_text(encoding="utf-8"))

    def test_distribution(self):
        counts = Counter(a["group"] for a in self.data["addresses"])
        self.assertEqual(dict(counts), {"automation_suspect": 132, "insufficient": 107, "pending_data": 61})
        self.assertEqual(self.data["counts"], dict(counts))
        self.assertEqual(len({a["address"] for a in self.data["addresses"]}), 300)

    def test_representatives_match_population(self):
        by = {a["address"]: a for a in self.data["addresses"]}
        reps = self.data["representatives"]
        self.assertEqual(len({r["address"] for r in reps}), 10)
        for r in reps:
            self.assertEqual(by[r["address"]]["group"], r["current_group"])

    def test_score_is_component_sum_and_group_follows_order(self):
        thr = self.data["score_threshold"]
        for a in self.data["addresses"]:
            self.assertAlmostEqual(a["score"], sum(a["components"].values()))
            # screen_scoring.score: 에피소드(0건) → 매도 관측 부족 → 점수 → 그 외
            pending = a["trades"]["status"] == "insufficient_observation"
            want = "pending_data" if pending else "automation_suspect" if a["score"] >= thr else "insufficient"
            self.assertEqual(a["group"], want, a["address"])
            self.assertEqual(a["independent_episodes"], 0)


def find_source():
    # 워크트리(.claude/worktrees/…)에서도 원래 체크아웃의 radius-data 를 찾는다.
    for base in (ROOT, *ROOT.parents):
        if (base / SOURCE).exists():
            return base / SOURCE
    return None


@unittest.skipUnless(find_source(), "원본 review_report.json 없음 (radius-data/ 는 레포 밖)")
class ScreenReviewSourceTest(unittest.TestCase):
    def test_export_reproduces_committed_file(self):
        spec = importlib.util.spec_from_file_location("export_screen_review", ROOT / "mockup-data" / "export_screen_review.py")
        mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
        raw = find_source().read_bytes()
        committed = json.loads(SCREEN.read_text(encoding="utf-8"))
        self.assertEqual(committed["meta"]["source_sha256"], hashlib.sha256(raw).hexdigest(),
                         "원본이 바뀜: python3 mockup-data/export_screen_review.py <원본> 다시 실행")
        fresh = mod.export(json.loads(raw), raw, SOURCE)
        fresh["meta"]["exported_at"] = committed["meta"]["exported_at"]
        self.assertEqual(fresh, committed)

    def test_representative_groups_equal_source_current(self):
        report = json.loads(find_source().read_text(encoding="utf-8"))
        committed = json.loads(SCREEN.read_text(encoding="utf-8"))
        self.assertEqual([r["current_group"] for r in committed["representatives"]],
                         [c["current"]["group"] for c in report["selected"]])
        self.assertEqual({a["address"]: a["group"] for a in committed["addresses"]},
                         {r["address"]: r["group"] for r in report["population"]})


if __name__ == "__main__":
    unittest.main()
