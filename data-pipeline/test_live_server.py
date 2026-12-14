"""site-server /api/screen: 입력 검증, EOA 확인, 하루 한도·환불, 결과 캐시, 대기열. 판정과 네트워크는 가짜로 바꾼다."""
import importlib.util
import json
import pathlib
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("radius_server", ROOT / "site-server" / "server.py")
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)

EOA = "0x" + "ab" * 20
EOA2 = "0x" + "cd" * 20
CONTRACT = "0x" + "ef" * 20


def fake_result(address, day="2026-11-12"):
    return {"screen_row": {"address": address, "group": "insufficient"}, "direct": {"transactions": 0},
            "tokens": {}, "meta": {"to_block": 1, "to_block_time": day + "T01:02:03Z"}}


class ScreenApiTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = dict(STATE=server.STATE, SCREEN_LIMIT=server.SCREEN_LIMIT, kind=server.screen_account_kind,
                          run=server.screen_run, utc_day=server.utc_day)
        server.STATE = pathlib.Path(self.tmp.name)
        server.SCREEN_LIMIT = 2
        server.JOBS.clear()
        self.release = threading.Event()
        self.release.set()
        self.ran = []
        self.fail_eoa2 = False

        def kind(address):
            if address == CONTRACT:
                return "contract"
            return "eoa"

        def run(address, progress):
            progress("검증기 실행 (1/2)")
            self.release.wait(5)
            self.ran.append(address)
            if address == EOA2 and self.fail_eoa2:
                raise server.live().LiveError("Alchemy 요청 한도를 넘었습니다. 잠시 뒤 다시 시도해 주세요", "rate_limit")
            return fake_result(address, server.utc_day())
        server.screen_account_kind, server.screen_run = kind, run
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def tearDown(self):
        self.release.set()
        self.httpd.shutdown()
        self.httpd.server_close()
        server.STATE, server.SCREEN_LIMIT = self.saved["STATE"], self.saved["SCREEN_LIMIT"]
        server.screen_account_kind, server.screen_run = self.saved["kind"], self.saved["run"]
        server.SCREEN_QUEUE.join()
        server.JOBS.clear()
        self.tmp.cleanup()

    def req(self, method, path, body=None, raw=None):
        data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
        r = urllib.request.Request(self.base + path, data, {"Content-Type": "application/json"}, method=method)
        try:
            with urllib.request.urlopen(r, timeout=10) as res:
                return res.status, json.loads(res.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def wait(self, jid):
        for _ in range(200):
            code, j = self.req("GET", f"/api/job/{jid}")
            if j["status"] != "running":
                return j
            time.sleep(0.02)
        self.fail("job did not finish")

    def test_rejects_bad_input(self):
        for body in ({"address": "0x123"}, {"address": "0x" + "g" * 40}, {"address": "0x" + "a" * 64}, {}, {"value": EOA}):
            code, res = self.req("POST", "/api/screen", body)
            self.assertEqual(code, 400, body)
            self.assertIn("40자리", res["error"])
        code, res = self.req("POST", "/api/screen", raw=b"{not json")
        self.assertEqual((code, res["error"]), (400, "요청 형식이 잘못됐습니다"))
        code, _ = self.req("GET", "/api/screen/0x12")
        self.assertEqual(code, 400)

    def test_contract_gets_clear_message_and_no_quota(self):
        code, res = self.req("POST", "/api/screen", {"address": CONTRACT.upper().replace("0X", "0x")})
        self.assertEqual(code, 400)
        self.assertTrue(res["contract"])
        self.assertIn("컨트랙트 주소", res["error"])
        self.assertEqual(server.screen_usage()["used"], 0)

    def test_job_result_cache_and_quota(self):
        code, res = self.req("GET", f"/api/screen/{EOA}")
        self.assertEqual((code, res["status"], res["quota"]), (200, "none", {"used": 0, "limit": 2}))
        code, res = self.req("POST", "/api/screen", {"address": EOA})
        self.assertEqual(code, 202)
        job = self.wait(res["job"])
        self.assertEqual(job["status"], "done")
        self.assertEqual(job["result"]["screen_row"]["address"], EOA)
        # 같은 날 다시: 저장된 결과, 횟수 안 씀
        code, res = self.req("POST", "/api/screen", {"address": EOA})
        self.assertEqual((code, res["status"], res["cached"]), (200, "done", True))
        code, res = self.req("GET", f"/api/screen/{EOA}")
        self.assertEqual((res["status"], res["quota"]["used"]), ("done", 1))
        usage = json.loads((server.STATE / "screen_usage.json").read_text())
        self.assertEqual((usage["day"], usage["used"]), (server.utc_day(), 1))
        self.assertTrue((server.STATE / "screen" / EOA / f"{server.utc_day()}.json").exists())
        # 한도 2: 하나 더 쓰고 나면 새 주소는 429
        code, res = self.req("POST", "/api/screen", {"address": EOA2})
        self.wait(res["job"])
        code, res = self.req("POST", "/api/screen", {"address": "0x" + "12" * 20})
        self.assertEqual(code, 429)
        self.assertTrue(res["quota"])
        self.assertIn("2회", res["error"])
        # 이미 계산한 주소는 한도와 상관없이 돌려준다
        code, res = self.req("POST", "/api/screen", {"address": EOA})
        self.assertEqual(code, 200)
        code, q = self.req("GET", "/api/quota")
        self.assertEqual(q["screen"], {"used": 2, "limit": 2})

    def test_quota_resets_on_new_utc_day(self):
        (server.STATE / "screen_usage.json").write_text(json.dumps({"day": "2000-01-01", "used": 2, "log": []}))
        self.assertEqual(server.screen_usage()["used"], 0)
        code, res = self.req("POST", "/api/screen", {"address": EOA})
        self.assertEqual(code, 202)
        self.wait(res["job"])

    def test_failure_refunds_quota_and_reports_readable_error(self):
        self.fail_eoa2 = True
        code, res = self.req("POST", "/api/screen", {"address": EOA2})
        job = self.wait(res["job"])
        self.assertEqual((job["status"], job["error_kind"]), ("error", "rate_limit"))
        self.assertIn("요청 한도", job["error"])
        self.assertEqual(server.screen_usage()["used"], 0)
        self.assertFalse((server.STATE / "screen" / EOA2).exists())

    def test_one_at_a_time_queue_and_duplicate_requests(self):
        self.release.clear()
        _, a = self.req("POST", "/api/screen", {"address": EOA})
        _, a2 = self.req("POST", "/api/screen", {"address": EOA})
        self.assertEqual(a["job"], a2["job"])  # 같은 주소는 같은 작업
        _, b = self.req("POST", "/api/screen", {"address": EOA2})
        for _ in range(100):
            _, ja = self.req("GET", f"/api/job/{a['job']}")
            if ja.get("step") == "검증기 실행 (1/2)":
                break
            time.sleep(0.02)
        _, jb = self.req("GET", f"/api/job/{b['job']}")
        self.assertEqual((ja["step"], jb["step"]), ("검증기 실행 (1/2)", "대기 중 (앞에 1건)"))
        _, q = self.req("GET", "/api/quota")
        self.assertEqual(q["running"], 2)  # 자동 배포는 대기 중인 판정이 있으면 건너뛴다
        self.assertEqual(server.screen_usage()["used"], 2)
        self.release.set()
        self.wait(b["job"])
        self.assertEqual(self.ran, [EOA, EOA2])


TX = "0x" + "1a" * 32
TX2 = "0x" + "2b" * 32
TX_MISSING = "0x" + "3c" * 32


def fake_tx(h):
    if h == TX_MISSING:
        return {"found": False, "final": False, "status": "not_found", "message": "이 해시의 거래를 Base 에서 찾지 못했습니다", "meta": {}}
    return {"found": True, "final": True, "status": "not_arbitrage", "tx": {"hash": h}, "episode": {}, "flows": {}, "meta": {}}


class TxApiTest(unittest.TestCase):
    """/api/tx: 입력 검증, 하루 한도·환불, 해시별 결과 캐시(판정 못 한 거래는 저장하지 않음), 대기열."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = dict(STATE=server.STATE, TX_LIMIT=server.TX_LIMIT, run=server.tx_run)
        server.STATE = pathlib.Path(self.tmp.name)
        server.TX_LIMIT = 2
        server.JOBS.clear()
        self.release = threading.Event()
        self.release.set()
        self.ran = []
        self.fail = False

        def run(h, progress):
            progress("검증기 실행")
            self.release.wait(5)
            self.ran.append(h)
            if self.fail:
                raise server.live().LiveError("Alchemy 응답이 없습니다 (시간 초과·네트워크 오류). 잠시 뒤 다시 시도해 주세요", "network")
            return fake_tx(h)
        server.tx_run = run
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def tearDown(self):
        self.release.set()
        self.httpd.shutdown()
        self.httpd.server_close()
        server.STATE, server.TX_LIMIT, server.tx_run = self.saved["STATE"], self.saved["TX_LIMIT"], self.saved["run"]
        server.TX_QUEUE.join()
        server.JOBS.clear()
        self.tmp.cleanup()

    req = ScreenApiTest.req
    wait = ScreenApiTest.wait

    def test_rejects_bad_input(self):
        for body in ({"hash": "0x123"}, {"hash": "0x" + "g" * 64}, {"hash": "0x" + "a" * 40}, {}, {"address": TX}, {"hash": 5}):
            code, res = self.req("POST", "/api/tx", body)
            self.assertEqual(code, 400, body)
        self.assertIn("64자리", self.req("POST", "/api/tx", {"hash": "0x1"})[1]["error"])
        code, res = self.req("POST", "/api/tx", raw=b"{not json")
        self.assertEqual((code, res["error"]), (400, "요청 형식이 잘못됐습니다"))
        self.assertEqual(self.req("GET", "/api/tx/0x12")[0], 400)
        self.assertEqual(self.req("GET", "/api/tx/" + "1a" * 32)[0], 400)
        self.assertEqual(server.tx_usage()["used"], 0)

    def test_job_result_cache_and_quota(self):
        code, res = self.req("GET", f"/api/tx/{TX}")
        self.assertEqual((code, res["status"], res["quota"]), (200, "none", {"used": 0, "limit": 2}))
        code, res = self.req("POST", "/api/tx", {"hash": TX.upper().replace("0X", "0x")})
        self.assertEqual(code, 202)
        job = self.wait(res["job"])
        self.assertEqual((job["status"], job["result"]["tx"]["hash"]), ("done", TX))
        self.assertTrue((server.STATE / "tx" / f"{TX}.json").exists())
        # 다시: 저장된 결과, 횟수 안 씀
        code, res = self.req("POST", "/api/tx", {"hash": TX})
        self.assertEqual((code, res["status"], res["cached"]), (200, "done", True))
        code, res = self.req("GET", f"/api/tx/{TX}")
        self.assertEqual((res["status"], res["cached"], res["quota"]["used"]), ("done", True, 1))
        # 한도 2: 하나 더 쓰면 새 거래는 429, 저장된 거래는 그대로
        _, res = self.req("POST", "/api/tx", {"hash": TX2})
        self.wait(res["job"])
        code, res = self.req("POST", "/api/tx", {"hash": "0x" + "4d" * 32})
        self.assertEqual((code, res["quota"]), (429, True))
        self.assertIn("2회", res["error"])
        self.assertEqual(self.req("POST", "/api/tx", {"hash": TX})[0], 200)
        _, q = self.req("GET", "/api/quota")
        self.assertEqual(q["tx"], {"used": 2, "limit": 2})
        self.assertEqual(q["screen"]["used"], 0)   # 주소 판정 한도와 따로 센다

    def test_unknown_transaction_is_shown_refunded_and_not_cached(self):
        _, res = self.req("POST", "/api/tx", {"hash": TX_MISSING})
        job = self.wait(res["job"])
        self.assertEqual((job["status"], job["result"]["status"]), ("done", "not_found"))
        self.assertEqual(server.tx_usage()["used"], 0)
        self.assertFalse((server.STATE / "tx" / f"{TX_MISSING}.json").exists())
        self.assertEqual(self.req("GET", f"/api/tx/{TX_MISSING}")[1]["status"], "none")

    def test_failure_refunds_quota_and_reports_readable_error(self):
        self.fail = True
        _, res = self.req("POST", "/api/tx", {"hash": TX})
        job = self.wait(res["job"])
        self.assertEqual((job["status"], job["error_kind"]), ("error", "network"))
        self.assertIn("Alchemy 응답이 없습니다", job["error"])
        self.assertEqual(server.tx_usage()["used"], 0)
        self.assertFalse((server.STATE / "tx").exists())

    def test_one_at_a_time_queue_and_duplicate_requests(self):
        self.release.clear()
        _, a = self.req("POST", "/api/tx", {"hash": TX})
        _, a2 = self.req("POST", "/api/tx", {"hash": TX})
        self.assertEqual(a["job"], a2["job"])
        _, b = self.req("POST", "/api/tx", {"hash": TX2})
        for _ in range(100):
            _, ja = self.req("GET", f"/api/job/{a['job']}")
            if ja.get("step") == "검증기 실행":
                break
            time.sleep(0.02)
        _, jb = self.req("GET", f"/api/job/{b['job']}")
        self.assertEqual((ja["step"], jb["step"]), ("검증기 실행", "대기 중 (앞에 1건)"))
        self.assertEqual(self.req("GET", f"/api/tx/{TX}")[1], {"status": "running", "job": a["job"], "quota": {"used": 2, "limit": 2}})
        self.release.set()
        self.wait(b["job"])
        self.assertEqual(self.ran, [TX, TX2])


if __name__ == "__main__":
    unittest.main()
