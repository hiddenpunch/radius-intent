"""#/verify 기대값(mockup-data/verify_expected.json)의 재현성·독립성·화면 탑재를 확인한다."""
import ast, importlib.util, json, pathlib, re, sys, unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "mockup-data" / "verify_expected.py"
EXPECTED = ROOT / "mockup-data" / "verify_expected.json"
INPUTS = ROOT / "data-pipeline" / "criteria_case_inputs.json"
SITE = ROOT / "site" / "index.html"
# 기대값 계산이 기대면 안 되는 파이프라인 모듈 (data-pipeline/*.py, llm-baseline/*.py 전부)
PIPELINE = {p.stem for d in ("data-pipeline", "llm-baseline") for p in (ROOT / d).glob("*.py")}
STDLIB_OK = {"hashlib", "json", "math", "pathlib", "sys", "collections", "datetime", "fractions"}


def load():
    spec = importlib.util.spec_from_file_location("verify_expected", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def strip_time(doc):
    doc = json.loads(json.dumps(doc))
    doc["meta"].pop("generated_at")
    return doc


class IndependenceTest(unittest.TestCase):
    def setUp(self):
        self.src = SCRIPT.read_text(encoding="utf-8")
        self.tree = ast.parse(self.src)

    def test_imports_only_whitelisted_stdlib(self):
        names = set()
        for node in ast.walk(self.tree):
            if isinstance(node, ast.Import):
                names |= {a.name.split(".")[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                names.add((node.module or "").split(".")[0])
        self.assertEqual(names - STDLIB_OK, set())
        self.assertEqual(names & PIPELINE, set())

    def test_no_dynamic_loading_or_subprocess(self):
        calls = {n.func.id if isinstance(n.func, ast.Name) else n.func.attr
                 for n in ast.walk(self.tree) if isinstance(n, ast.Call) and isinstance(n.func, (ast.Name, ast.Attribute))}
        for bad in ("__import__", "exec", "eval", "exec_module", "spec_from_file_location", "import_module", "run", "Popen", "system"):
            self.assertNotIn(bad, calls)
        for bad in ("importlib", "subprocess", "runpy", "sys.path"):
            self.assertNotIn(bad, self.src)

    def test_does_not_open_system_outputs(self):
        # 시스템 출력 파일·JS 를 경로로 만들어 읽지 않는다 (meta 의 출처 문자열은 표시용).
        joined = [n.right.value for n in ast.walk(self.tree) if isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div)
                  and isinstance(n.right, ast.Constant) and isinstance(n.right.value, str)]
        for name in joined:
            self.assertNotIn(name, ("criteria_case_results.json", "screen_review.json", "review_report.json"))
            self.assertFalse(name.endswith(".js"), name)  # rules.js 등 시스템 JS 를 읽지 않는다


class ReproduceTest(unittest.TestCase):
    def test_rerun_gives_same_result_except_time(self):
        mod = load()
        committed = json.loads(EXPECTED.read_text(encoding="utf-8"))
        fresh, _ = mod.build(committed)
        self.assertEqual(strip_time(fresh), strip_time(committed),
                         "기대값이 바뀜: python3 mockup-data/verify_expected.py 다시 실행")

    def test_without_radius_data_keeps_committed_address_checks(self):
        # radius-data 가 없는 PC: 주소 검사는 커밋된 값 그대로, 나머지는 레포 원본에서 다시 계산.
        mod = load()
        mod.find_radius = lambda: None
        committed = json.loads(EXPECTED.read_text(encoding="utf-8"))
        fresh, status = mod.build(committed)
        self.assertIn("radius-data 없음", status)
        self.assertEqual(strip_time(fresh), strip_time(committed))

    def test_structure(self):
        data = json.loads(EXPECTED.read_text(encoding="utf-8"))
        self.assertEqual(set(data["groups"]), set("abcde"))
        ids = [c["id"] for c in data["checks"]]
        self.assertEqual(len(ids), len(set(ids)))
        for c in data["checks"]:
            self.assertIn(c["group"], data["groups"])
            self.assertTrue(c["method"].strip())
            if c.get("excluded"):
                self.assertTrue(c["reason"].strip())
                continue
            self.assertTrue(c["items"] and c["field_specs"], c["id"])
            for it in c["items"]:
                self.assertEqual(set(it["expected"]) >= {s["name"] for s in c["field_specs"]}, True, c["id"])
            for s in c["field_specs"]:
                self.assertIn(s["cmp"], ("eq", "frac", "tol", "set", "len"))
                self.assertIn(s["src"], ("criteria", "criteriaInputs", "screen"))
                self.assertTrue(s.get("path") or s.get("sum_paths"))
        addr = [i for c in data["checks"] if c["id"].startswith(("c.rep.", "c.rest")) for i in c["items"]]
        self.assertEqual(len({i["key"] for i in addr}), 300)
        self.assertIn("정답", data["meta"]["scope"])


def embedded_data(html):
    m = re.search(r"const D = (\{.*?\});\n", html, re.S)
    return json.loads(m.group(1).replace("<\\/", "</"))


@unittest.skipUnless(SITE.exists(), "site/ 미빌드: bash deploy/build.sh 후 실행")
class PageDataTest(unittest.TestCase):
    def test_page_embeds_expected_and_inputs_verbatim(self):
        if SITE.stat().st_mtime < max(EXPECTED.stat().st_mtime, INPUTS.stat().st_mtime):
            self.skipTest("site/가 verify_expected.json보다 오래됨: bash deploy/build.sh 후 실행")
        data = embedded_data(SITE.read_text(encoding="utf-8"))
        self.assertEqual(data["verify"], json.loads(EXPECTED.read_text(encoding="utf-8")))
        inputs = json.loads(INPUTS.read_text(encoding="utf-8"))
        self.assertEqual(data["criteriaInputs"], {k: inputs[k] for k in ("transactions", "transfers")})


if __name__ == "__main__":
    unittest.main()
