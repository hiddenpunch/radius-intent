"""화면(site/index.html)에 실린 판정 사례·주소 검사 결과가 원본 JSON과 같은지 확인한다."""
import hashlib, importlib.util, json, pathlib, re, unittest
from collections import Counter

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = ROOT / "site" / "index.html"
RESULTS = ROOT / "data-pipeline" / "criteria_case_results.json"
SCREEN = ROOT / "mockup-data" / "screen_review.json"
SOURCE = "radius-data/liquidation/deliverables-v10-direct-v3/review_report.json"  # gitignore: 레포 밖 원본 (검증기 v3 + 청산 판정기 켠 보고서. 검증기 v2 는 liquidation/deliverables-v9-liquidation, v8 은 random300/deliverables-v8-direct, 끈 v6 은 deliverables-v6, v1 은 deliverables-v7-direct)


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
        # v8-direct: 직접 근거 검증기 v2 가 25개 주소를 아비트라지 단계로 올렸다
        # (v7-direct·검증기 v1 은 127/103/61, 에피소드 5·강함 4. v6 은 132/107/61, 아비트라지 0)
        # v9-liquidation: 청산 판정기를 켜도 같다 (무작위 300개의 검사 거래에 청산 이벤트가 0건)
        # v10-direct-v3: 검증기 v3 로 8개 주소가 더 에피소드 근거로 올랐다 (자동화 의심 123→121, 근거 부족 91→85, 에피소드 16→24)
        counts = Counter(a["group"] for a in self.data["addresses"])
        self.assertEqual(dict(counts), {"automation_suspect": 121, "insufficient": 85, "pending_data": 61,
                                        "arbitrage_episode": 24, "arbitrage_strong": 9})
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
            # screen_scoring.score: 독립 에피소드(strong: 2건 이상+점수 기준 이상) → 에피소드 1건 이상
            # → 독립 청산(같은 기준) → 매도 관측 부족 → 점수 → 그 외
            pending = a["trades"]["status"] == "insufficient_observation"
            n, m = a["independent_episodes"], a.get("independent_liquidation_episodes", 0)
            want = ("arbitrage_strong" if n >= 2 and a["score"] >= thr and not pending else "arbitrage_episode" if n
                    else "liquidation_strong" if m >= 2 and a["score"] >= thr and not pending else "liquidation_episode" if m
                    else "pending_data" if pending else "automation_suspect" if a["score"] >= thr else "insufficient")
            self.assertEqual(a["group"], want, a["address"])
            if n:  # 독립 에피소드는 검증된 거래 수 이하다 (같은 거래를 겹쳐 세지 않는다)
                self.assertGreaterEqual(a["direct_evidence"]["validated"], n, a["address"])
            if m:
                self.assertGreaterEqual(a["liquidation"]["validated"], m, a["address"])


REGEN = ("재생성 순서는 mockup-data/VERIFY.md: 분석 코드가 바뀌었으면 build_screen_report.py → "
         "python3 mockup-data/export_screen_review.py (기본: deliverables-v10-direct-v3) → python3 mockup-data/export_direct_evidence.py → "
         "python3 mockup-data/verify_expected.py → bash deploy/build.sh")


class ScreenReviewCodeVersionTest(unittest.TestCase):
    """커밋된 시스템 결과를 만든 코드와 현재 코드가 같아야 한다. 다르면 저장된 '일치'가 예전 코드 기준이다."""

    def setUp(self):
        self.meta = json.loads(SCREEN.read_text(encoding="utf-8"))["meta"]

    def test_exporter_unchanged_since_export(self):
        gen = self.meta["generator"]
        self.assertEqual(gen["sha256"], hashlib.sha256((ROOT / gen["file"]).read_bytes()).hexdigest(),
                         f"{gen['file']} 가 screen_review.json 생성 뒤 바뀜. " + REGEN)

    def test_analysis_code_unchanged_since_report(self):
        code = self.meta["system_code_sha256"]
        self.assertIn("data-pipeline/screen_scoring.py", code)
        changed = [f for f, h in code.items() if hashlib.sha256((ROOT / f).read_bytes()).hexdigest() != h]
        self.assertEqual(changed, [], "시스템 결과(review_report.json)를 만든 분석 코드가 바뀜. " + REGEN)

    def test_evidence_details_come_from_recorded_raw(self):
        # 근거 거래의 블록·수량은 보고서가 가리킨 원문에서만 온다 (원문 해시가 주소마다 남아 있다).
        for a in json.loads(SCREEN.read_text(encoding="utf-8"))["addresses"]:
            self.assertRegex(a["raw_source"]["sha256"], r"^[0-9a-f]{64}$")
            self.assertTrue(a["raw_source"]["file"].endswith(f"/raw/{a['address']}.json"), a["address"])
            for e in a["evidence"]:
                for m in e["moves"]:
                    self.assertRegex(m["ptr"], r"^/(out|in)/\d+$")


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
        report = json.loads(raw)
        fresh = mod.export(report, raw, SOURCE, mod.raw_root_of(find_source(), report["population"][0]["address"]))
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
