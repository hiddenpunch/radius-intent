"""화면(site/index.html)에 실린 판정 사례가 criteria_case_results.json과 같은지 확인한다."""
import json, pathlib, re, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SITE = ROOT / "site" / "index.html"
RESULTS = ROOT / "data-pipeline" / "criteria_case_results.json"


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


if __name__ == "__main__":
    unittest.main()
