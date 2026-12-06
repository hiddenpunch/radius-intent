"""site-server /api/review: 토큰(없음·틀림·맞음), 입력 검증, 요청 크기, 하루 한도, append-only, CSV 내보내기."""
import csv
import importlib.util
import io
import json
import os
import pathlib
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

import review_labels as rl

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("radius_server_review", ROOT / "site-server" / "server.py")
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)

TOKEN = "test-token-" + "x" * 20
TX = "0x" + "ab" * 32


def body(**kw):
    b = dict(id="AS001", tx_hash=TX, label="arbitrage", liquidation=0, flash_loan=1, note="두 풀 순환",
             labeler="검토자A", guide_version=rl.GUIDE_VERSION)
    b.update(kw)
    return b


class ReviewApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = dict(STATE=server.STATE, ENV_FILE=server.ENV_FILE, LIMIT=server.REVIEW_LIMIT,
                          env=os.environ.pop("REVIEW_TOKEN", None), open=os.environ.pop("REVIEW_OPEN", None))
        server.STATE = pathlib.Path(self.tmp.name)
        server.ENV_FILE = pathlib.Path(self.tmp.name) / "missing.env"
        server.REVIEW_LIMIT = 5
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        server.STATE, server.ENV_FILE, server.REVIEW_LIMIT = self.saved["STATE"], self.saved["ENV_FILE"], self.saved["LIMIT"]
        os.environ.pop("REVIEW_OPEN", None)
        if self.saved["open"] is not None:
            os.environ["REVIEW_OPEN"] = self.saved["open"]
        os.environ.pop("REVIEW_TOKEN", None)
        if self.saved["env"] is not None:
            os.environ["REVIEW_TOKEN"] = self.saved["env"]
        self.tmp.cleanup()

    def req(self, method, path, payload=None, token=None, raw=None, headers=None):
        data = raw if raw is not None else (json.dumps(payload).encode() if payload is not None else None)
        h = {"Content-Type": "application/json", **({"X-Review-Token": token} if token is not None else {}), **(headers or {})}
        r = urllib.request.Request(self.base + path, data, h, method=method)
        try:
            with urllib.request.urlopen(r, timeout=10) as res:
                return res.status, res.read(), dict(res.headers)
        except urllib.error.HTTPError as e:
            return e.code, e.read(), dict(e.headers)

    def post(self, payload=None, token=TOKEN, **kw):
        code, b, _ = self.req("POST", "/api/review", payload if payload is not None else body(), token, **kw)
        return code, json.loads(b)

    def lines(self):
        return [l for f in sorted((server.STATE / "reviews").glob("*.jsonl")) for l in f.read_text(encoding="utf-8").splitlines()]

    def test_no_token_configured_is_503_and_saves_nothing(self):
        code, res = self.post()
        self.assertEqual((code, res["disabled"]), (503, True))
        self.assertIn("CSV 내려받기", res["error"])
        code, b, _ = self.req("GET", "/api/review/export", token=TOKEN)
        self.assertEqual(code, 503)
        code, b, _ = self.req("GET", "/api/review/status")
        self.assertEqual(json.loads(b), {"enabled": False, "open": False, "used": 0, "limit": 5, "guide_version": rl.GUIDE_VERSION,
                                         "sandwich_guide_version": rl.SANDWICH_GUIDE_VERSION})
        self.assertFalse((server.STATE / "reviews").exists())

    def test_open_mode_saves_without_token(self):
        os.environ["REVIEW_OPEN"] = "Yes"
        code, b, _ = self.req("GET", "/api/review/status")
        st = json.loads(b)
        self.assertEqual((st["open"], st["enabled"], st["used"]), (True, True, 0))
        self.assertEqual(self.post(token=None)[0], 201)
        self.assertEqual(len(self.lines()), 1)
        self.assertEqual(self.post(body(tx_hash="0x12"), token=None)[0], 400)   # 검증은 그대로
        code, b, _ = self.req("GET", "/api/review/export")
        self.assertEqual(code, 200)
        self.assertIn(TX, b.decode())
        server.REVIEW_LIMIT = 1
        self.assertEqual(self.post(token=None)[0], 429)                          # 하루 한도도 그대로
        self.assertEqual(len(self.lines()), 1)

    def test_open_mode_wins_over_token_and_reads_env_file(self):
        os.environ["REVIEW_TOKEN"] = TOKEN
        server.ENV_FILE.write_text("REVIEW_OPEN=true\n")
        self.assertEqual(self.post(token=None)[0], 201)
        self.assertEqual(self.post(token="wrong")[0], 201)

    def test_open_zero_or_unset_stays_closed(self):
        for v in ("0", "false", "", "no"):
            os.environ["REVIEW_OPEN"] = v
            self.assertEqual(self.post(token=None)[0], 503, v)
            os.environ["REVIEW_TOKEN"] = TOKEN
            self.assertEqual(self.post(token=None)[0], 401, v)
            self.assertEqual(self.post(token=TOKEN)[0], 201, v)
            os.environ.pop("REVIEW_TOKEN")
            self.assertEqual(json.loads(self.req("GET", "/api/review/status")[1])["open"], False)
            self.tmp_reset()

    def tmp_reset(self):
        for f in (server.STATE / "reviews").glob("*.jsonl"):
            f.unlink()

    def test_token_from_env_file(self):
        server.ENV_FILE.write_text("ALCHEMY_API_KEY=zzz\nREVIEW_TOKEN=" + TOKEN + "\n")
        self.assertEqual(self.post()[0], 201)

    def test_missing_or_wrong_token_is_401(self):
        os.environ["REVIEW_TOKEN"] = TOKEN
        for t in (None, "", "wrong", TOKEN[:-1], TOKEN + "x"):
            code, res = self.post(token=t)
            self.assertEqual(code, 401, t)
            self.assertNotIn(TOKEN, json.dumps(res))
        self.assertEqual(self.lines(), [])
        self.assertEqual(self.req("GET", "/api/review/export", token="wrong")[0], 401)

    def test_saves_one_record_with_time_guide_and_hash(self):
        os.environ["REVIEW_TOKEN"] = TOKEN
        code, res = self.post(body(tx_hash=TX.upper().replace("0X", "0x"), note="  메모  ", labeler=" 검토자A "))
        self.assertEqual(code, 201)
        (line,) = self.lines()
        rec = json.loads(line)
        self.assertEqual(rec["record_id"], res["record_id"])
        self.assertEqual((rec["tx_hash"], rec["label"], rec["flash_loan"], rec["liquidation"], rec["note"], rec["labeler"]),
                         (TX, "arbitrage", 1, 0, "메모", "검토자A"))
        self.assertEqual((rec["guide_version"], rec["channel"], rec["id"]), (rl.GUIDE_VERSION, "server", "AS001"))
        self.assertRegex(rec["reviewed_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertTrue((server.STATE / "reviews" / f"{rec['reviewed_at'][:10]}.jsonl").exists())
        self.assertNotIn(TOKEN, line)
        code, b, _ = self.req("GET", "/api/review/status")
        self.assertEqual((json.loads(b)["enabled"], json.loads(b)["used"]), (True, 1))

    def test_rejects_bad_input(self):
        os.environ["REVIEW_TOKEN"] = TOKEN
        bad = [body(tx_hash="0x12"), body(tx_hash="0x" + "g" * 64), body(tx_hash=None), body(label="arb"),
               body(label="unclear", note=" "), body(liquidation=2), body(flash_loan="yes"), body(flash_loan=0.5),
               body(note="x" * (rl.NOTE_MAX + 1)), body(note="a\x00b"), body(labeler=""), body(labeler="x" * 41),
               body(labeler="a\nb"), body(labeler="a\tb"), body(note="짝 없는 \ud800"), body(labeler="\udc00"),
               body(guide_version="label-guide-v0"), body(id="AS001; DROP"), [1, 2]]
        for b in bad:
            code, res = self.post(b)
            self.assertEqual(code, 400, b)
            self.assertTrue(res["error"])
        self.assertEqual(self.post(raw=b"{not json")[0], 400)
        self.assertEqual(self.lines(), [])
        self.assertEqual(self.post(body(label="unclear", note="로그를 못 읽음"))[0], 201)

    def test_request_size_limit(self):
        os.environ["REVIEW_TOKEN"] = TOKEN
        code, res = self.post(raw=b"{" + b" " * (server.REVIEW_MAX_BODY + 10) + b"}")
        self.assertEqual(code, 413)
        self.assertEqual(self.lines(), [])

    def test_append_only_and_daily_limit(self):
        os.environ["REVIEW_TOKEN"] = TOKEN
        server.REVIEW_LIMIT = 2
        self.assertEqual(self.post(body(label="arbitrage"))[0], 201)
        first = self.lines()[0]
        self.assertEqual(self.post(body(label="not_arbitrage"))[0], 201)  # 같은 거래를 다시: 덮어쓰지 않고 한 줄 더
        self.assertEqual(self.lines()[0], first)
        self.assertEqual([json.loads(l)["label"] for l in self.lines()], ["arbitrage", "not_arbitrage"])
        code, res = self.post(body(label="unclear", note="x"))
        self.assertEqual((code, res["quota"]), (429, True))
        self.assertEqual(len(self.lines()), 2)

    def test_saved_returns_last_record_per_tx_without_note(self):
        os.environ["REVIEW_TOKEN"] = TOKEN
        tx2 = "0x" + "cd" * 32
        self.post(body(label="arbitrage", labeler="A", note="첫 기록"))
        self.post(body(tx_hash=tx2, label="lp_redemption", labeler="B", note="비밀 메모"))
        self.post(body(label="not_arbitrage", labeler="C", note="나중 기록", flash_loan=0, liquidation=1))
        code, b, headers = self.req("GET", "/api/review/saved", token=TOKEN)
        self.assertEqual(code, 200)
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertTrue(headers["Content-Type"].startswith("application/json"))
        items = json.loads(b)["items"]
        self.assertEqual(set(items), {TX, tx2})
        keys = {"label", "flash_loan", "liquidation", "labeler", "reviewed_at"}
        self.assertEqual(set(items[TX]), keys)
        self.assertEqual((items[TX]["label"], items[TX]["labeler"], items[TX]["flash_loan"], items[TX]["liquidation"]),
                         ("not_arbitrage", "C", 0, 1))
        self.assertEqual(items[tx2]["labeler"], "B")
        self.assertNotIn("note", b.decode())
        self.assertNotIn("비밀 메모", b.decode())

    def test_saved_empty_and_same_access_rule_as_export(self):
        for path in ("/api/review/saved", "/api/review/export"):          # 토큰 설정 없음 503
            self.assertEqual(self.req("GET", path, token=TOKEN)[0], 503)
        os.environ["REVIEW_TOKEN"] = TOKEN
        for path in ("/api/review/saved", "/api/review/export"):          # 없음·틀림 401
            self.assertEqual(self.req("GET", path)[0], 401)
            self.assertEqual(self.req("GET", path, token="wrong")[0], 401)
        code, b, _ = self.req("GET", "/api/review/saved", token=TOKEN)
        self.assertEqual((code, json.loads(b)), (200, {"items": {}, "sandwich": {}}))
        os.environ["REVIEW_OPEN"] = "1"                                   # 열린 모드는 토큰 없이
        self.assertEqual(self.req("GET", "/api/review/saved")[0], 200)
        self.assertEqual(self.req("GET", "/api/review/export")[0], 200)

    def test_export_csv_feeds_the_evaluation(self):
        os.environ["REVIEW_TOKEN"] = TOKEN
        self.post(body(label="arbitrage", labeler="A"))
        self.post(body(label="not_arbitrage", labeler="A", note='쉼표, "따옴표"\n둘째 줄'))
        self.post(body(tx_hash="0x" + "cd" * 32, label="lp_redemption", labeler="B", note="=1+2 수식 아님"))
        code, b, headers = self.req("GET", "/api/review/export", token=TOKEN)
        self.assertEqual(code, 200)
        self.assertTrue(headers["Content-Type"].startswith("text/csv"))
        rows = list(csv.DictReader(io.StringIO(b.decode())))
        self.assertEqual(list(rows[0]), list(rl.EXPORT_COLUMNS))
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1]["note"], '쉼표, "따옴표"\n둘째 줄')
        self.assertEqual(rows[2]["note"], "'=1+2 수식 아님")  # 엑셀이 수식으로 읽지 않게
        p = server.STATE / "export.csv"
        p.write_bytes(b)
        records, rejected = rl.read_csv(p)
        self.assertEqual((len(records), rejected), (3, []))
        self.assertEqual(records[2]["note"], "=1+2 수식 아님")  # 읽을 때 ' 를 뗀다
        labels, conflicts = rl.resolve(records)
        self.assertEqual((labels[TX]["label"], labels["0x" + "cd" * 32]["label"], conflicts), ("not_arbitrage", "lp_redemption", {}))
        self.assertNotIn(TOKEN.encode(), b)

    def sw(self, **kw):
        b = dict(set="sandwich", id="SW001", tx_hash=TX, label="sandwich", note="", labeler="검토자A",
                 guide_version=rl.SANDWICH_GUIDE_VERSION)
        b.update(kw)
        return b

    def test_sandwich_saves_with_set_and_its_own_labels(self):
        os.environ["REVIEW_TOKEN"] = TOKEN
        code, res = self.post(self.sw())
        self.assertEqual(code, 201)
        rec = json.loads(self.lines()[0])
        self.assertEqual((rec["set"], rec["id"], rec["label"], rec["guide_version"], rec["liquidation"], rec["flash_loan"], rec["channel"]),
                         ("sandwich", "SW001", "sandwich", rl.SANDWICH_GUIDE_VERSION, 0, 0, "server"))
        for b in (self.sw(label="arbitrage"), body(label="sandwich"), self.sw(guide_version=rl.GUIDE_VERSION), self.sw(id="RV001"),
                  self.sw(label="unclear"), self.sw(set="other"), self.sw(liquidation=1)):
            code, res = self.post(b)
            self.assertEqual(code, 400, b)
            self.assertTrue(res["error"])
        self.assertEqual(len(self.lines()), 1)
        self.assertEqual(self.post(self.sw(label="not_sandwich", labeler="B"))[0], 201)   # 고치지 않고 한 줄 더 (append-only)
        self.assertEqual([json.loads(l)["label"] for l in self.lines()], ["sandwich", "not_sandwich"])

    def test_saved_and_export_keep_the_sets_apart(self):
        """샌드위치 앞 거래가 아비트라지 검토 거래와 같은 해시여도 서로 덮지 않는다."""
        os.environ["REVIEW_TOKEN"] = TOKEN
        self.post(body(label="arbitrage", labeler="A"))
        self.post(self.sw(label="not_sandwich", labeler="B", note="비밀 메모"))
        self.post(self.sw(id="SW002", tx_hash="0x" + "cd" * 32, label="unclear", note="조각 모름", labeler="C"))
        code, b, _ = self.req("GET", "/api/review/saved", token=TOKEN)
        d = json.loads(b)
        self.assertEqual(d["items"], {TX: {"label": "arbitrage", "flash_loan": 1, "liquidation": 0, "labeler": "A",
                                           "reviewed_at": d["items"][TX]["reviewed_at"]}})
        self.assertEqual({k: (v["tx_hash"], v["label"], v["labeler"]) for k, v in d["sandwich"].items()},
                         {"SW001": (TX, "not_sandwich", "B"), "SW002": ("0x" + "cd" * 32, "unclear", "C")})
        self.assertEqual(set(d["sandwich"]["SW001"]), {"tx_hash", "label", "labeler", "reviewed_at"})
        self.assertNotIn("비밀 메모", b.decode())
        code, b, _ = self.req("GET", "/api/review/export", token=TOKEN)
        rows = list(csv.DictReader(io.StringIO(b.decode())))
        self.assertEqual([(r["id"], r["set"], r["guide_version"]) for r in rows],
                         [("AS001", "arbitrage", rl.GUIDE_VERSION), ("SW001", "sandwich", rl.SANDWICH_GUIDE_VERSION),
                          ("SW002", "sandwich", rl.SANDWICH_GUIDE_VERSION)])
        p = server.STATE / "export.csv"
        p.write_bytes(b)
        self.assertEqual([r["label"] for r in rl.read_csv(p)[0]], ["arbitrage"])          # 아비트라지 채점에는 샌드위치가 섞이지 않는다
        self.assertEqual([r["label"] for r in rl.read_csv(p, review_set="sandwich")[0]], ["not_sandwich", "unclear"])


if __name__ == "__main__":
    unittest.main()
