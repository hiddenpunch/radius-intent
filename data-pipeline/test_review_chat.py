"""site-server /api/review/chat: 꺼짐, 암호 없이 열림, 없는 건·제외 건, 길이 제한, 하루·동시·접속 주소당 분당 한도,
프롬프트에 들어가는 자료(서버 쪽 파일만), 답은 글자 그대로, CLI 호출 인자·환경·작업 폴더 (실제 claude 는 부르지 않는다)."""
import importlib.util
import json
import os
import pathlib
import stat
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("radius_server_chat", ROOT / "site-server" / "server.py")
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)

ITEMS = {it["id"]: it for it in json.load(open(ROOT / "mockup-data" / "review_items.json", encoding="utf-8"))["items"]}
SUGG = json.load(open(ROOT / "mockup-data" / "review_suggestions.json", encoding="utf-8"))["items"]
EXCLUDED = next(i for i, it in ITEMS.items() if it.get("excluded"))


class ReviewChatTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.saved = dict(STATE=server.STATE, ENV_FILE=server.ENV_FILE, LIMIT=server.CHAT_DAY_LIMIT, ready=server.chat_cli_ready,
                          ask=server.chat_cli_ask, timeout=server.CHAT_TIMEOUT, claude=server.run_llm.CLAUDE,
                          per_min=server.CHAT_IP_PER_MIN, env={k: os.environ.pop(k, None) for k in ("REVIEW_CHAT",)})
        server._chat_ip.clear()
        server.STATE = pathlib.Path(self.tmp.name)
        server.ENV_FILE = pathlib.Path(self.tmp.name) / "missing.env"
        self.prompts = []
        self.answer = "답"
        server.chat_cli_ready = lambda: True

        def ask(prompt):
            self.prompts.append(prompt)
            return self.answer
        server.chat_cli_ask = ask
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        self.base = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        server.STATE, server.ENV_FILE, server.CHAT_DAY_LIMIT = self.saved["STATE"], self.saved["ENV_FILE"], self.saved["LIMIT"]
        server.chat_cli_ready, server.chat_cli_ask, server.CHAT_TIMEOUT = self.saved["ready"], self.saved["ask"], self.saved["timeout"]
        server.run_llm.CLAUDE, server.CHAT_IP_PER_MIN = self.saved["claude"], self.saved["per_min"]
        server._chat_ip.clear()
        for k, v in self.saved["env"].items():
            os.environ.pop(k, None)
            if v is not None:
                os.environ[k] = v
        self.tmp.cleanup()

    def on(self):
        os.environ["REVIEW_CHAT"] = "1"

    def req(self, method, path, payload=None, raw=None, headers=None):
        data = raw if raw is not None else (json.dumps(payload).encode() if payload is not None else None)
        h = {"Content-Type": "application/json", **(headers or {})}
        r = urllib.request.Request(self.base + path, data, h, method=method)
        try:
            with urllib.request.urlopen(r, timeout=20) as res:
                return res.status, json.loads(res.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def ask(self, payload=None, **kw):
        return self.req("POST", "/api/review/chat", payload if payload is not None else {"id": "RV089", "question": "왜?"}, **kw)

    def status(self):
        return self.req("GET", "/api/review/chat/status")[1]

    def test_off_is_disabled_and_on_needs_no_key(self):
        self.assertEqual(self.status(), {"enabled": False})
        code, res = self.ask()
        self.assertEqual((code, res["disabled"]), (503, True))
        for v in ("0", "false", "no", ""):
            os.environ["REVIEW_CHAT"] = v
            self.assertEqual(self.status(), {"enabled": False}, v)
            self.assertEqual(self.ask()[0], 503, v)
        self.on()
        server.chat_cli_ready = lambda: False                 # CLI 를 쓸 수 없으면 꺼짐
        self.assertEqual(self.status(), {"enabled": False})
        self.assertEqual(self.ask()[0], 503)
        self.assertEqual(self.prompts, [])
        server.chat_cli_ready = lambda: True                  # 켜져 있으면 암호 없이 열린다
        self.assertEqual(self.status(), {"enabled": True})
        self.assertEqual(self.ask(), (200, {"answer": "답"}))

    def test_defaults(self):
        self.assertEqual((server.CHAT_DAY_LIMIT, server.CHAT_IP_PER_MIN, server.CHAT_SLOTS._initial_value), (500, 5, 2))

    def test_settings_from_env_file(self):
        server.ENV_FILE.write_text("ALCHEMY_API_KEY=zzz\nREVIEW_CHAT=true\n")
        self.assertEqual(self.status(), {"enabled": True})
        self.assertEqual(self.ask(), (200, {"answer": "답"}))

    def test_per_ip_per_minute_limit(self):
        self.on()
        cf = lambda ip: {"CF-Connecting-IP": ip}
        for _ in range(5):
            self.assertEqual(self.ask(headers=cf("198.51.100.1"))[0], 200)
        code, res = self.ask(headers=cf("198.51.100.1"))
        self.assertEqual((code, res.get("rate")), (429, True))
        self.assertIn("1분에 5회", res["error"])
        self.assertEqual(self.ask(headers=cf("198.51.100.2"))[0], 200)          # 다른 주소는 따로 센다
        # CF-Connecting-IP 가 있으면 X-Forwarded-For 는 보지 않는다
        self.assertEqual(self.ask(headers={**cf("198.51.100.1"), "X-Forwarded-For": "203.0.113.9"})[0], 429)
        # 없으면 X-Forwarded-For 의 첫 값, 그것도 없으면 소켓 주소(127.0.0.1)
        for _ in range(5):
            self.assertEqual(self.ask(headers={"X-Forwarded-For": "203.0.113.7, 10.0.0.1"})[0], 200)
        self.assertEqual(self.ask(headers={"X-Forwarded-For": "203.0.113.7"})[0], 429)
        self.assertEqual(self.ask(headers={"X-Forwarded-For": "10.0.0.1"})[0], 200)
        for _ in range(5):
            self.assertEqual(self.ask()[0], 200)
        self.assertEqual(self.ask()[0], 429)
        self.assertEqual(set(server._chat_ip), {"198.51.100.1", "198.51.100.2", "203.0.113.7", "10.0.0.1", "127.0.0.1"})
        used = json.loads((server.STATE / "chat_usage.json").read_text())["used"]
        self.assertEqual(used, len(self.prompts))                                # 분당 제한으로 거절된 건 하루 횟수를 쓰지 않는다
        # 60초가 지나면 다시 쓸 수 있다
        server._chat_ip["127.0.0.1"] = [t - 61 for t in server._chat_ip["127.0.0.1"]]
        self.assertEqual(self.ask()[0], 200)

    def test_no_per_ip_daily_limit(self):
        """한 주소가 하루에 30번 넘게 물어도 분당 5회만 지키면 된다 (하루 전체 한도만 있다)."""
        self.on()
        for k in range(40):
            if k and k % 5 == 0:   # 1분이 지난 것처럼
                server._chat_ip["127.0.0.1"] = [t - 61 for t in server._chat_ip["127.0.0.1"]]
            self.assertEqual(self.ask()[0], 200, k)
        self.assertEqual(json.loads((server.STATE / "chat_usage.json").read_text())["used"], 40)

    def test_unknown_or_excluded_item_is_404(self):
        self.on()
        for rid in ("RV999", EXCLUDED, None, 89, ["RV089"]):
            self.assertEqual(self.ask({"id": rid, "question": "왜?"})[0], 404, rid)
        self.assertEqual(self.prompts, [])

    def test_length_limits(self):
        self.on()
        for q in ("", "   ", None, 3, "x" * (server.CHAT_Q_MAX + 1)):
            self.assertEqual(self.ask({"id": "RV089", "question": q})[0], 400, q)
        self.assertEqual(self.ask(raw=b"{not json")[0], 400)
        self.assertEqual(self.ask(raw=b"[1, 2]")[0], 400)
        self.assertEqual(self.ask(raw=b"{" + b" " * (server.CHAT_MAX_BODY + 10) + b"}")[0], 413)
        self.assertEqual(self.prompts, [])
        self.assertEqual(self.ask({"id": "RV089", "question": "가" * server.CHAT_Q_MAX})[0], 200)
        # 이전 대화: 최근 6개만, 총 8,000자를 넘으면 오래된 것부터 뺀다. q·a 가 글자가 아니면 버린다
        hist = [{"q": f"Q{i}", "a": f"A{i}"} for i in range(10)] + [{"q": 1, "a": "x"}, "bad"]
        self.ask({"id": "RV089", "question": "왜?", "history": hist})
        p = self.prompts[-1]
        self.assertTrue(all(f"질문: Q{i}" in p for i in range(4, 10)) and not any(f"Q{i}\n" in p for i in range(4)))
        big = [{"q": "old", "a": "o" * 5000}, {"q": "mid", "a": "m" * 2000}, {"q": "new", "a": "n" * 1000}]
        self.ask({"id": "RV089", "question": "왜?", "history": big})
        p = self.prompts[-1]
        self.assertTrue("질문: new" in p and "질문: mid" in p and "질문: old" not in p)

    def test_daily_limit_429_and_usage_has_no_text(self):
        self.on()
        server.CHAT_DAY_LIMIT = 2
        self.assertEqual(self.ask({"id": "RV089", "question": "비밀질문1"})[0], 200)
        self.assertEqual(self.ask({"id": "RV089", "question": "비밀질문2"}, headers={"CF-Connecting-IP": "198.51.100.3"})[0], 200)
        code, res = self.ask(headers={"CF-Connecting-IP": "198.51.100.4"})   # 하루 한도는 주소와 관계없이 전체
        self.assertEqual((code, res["quota"]), (429, True))
        self.assertIn("2회", res["error"])
        self.assertEqual(len(self.prompts), 2)
        u = (server.STATE / "chat_usage.json").read_text(encoding="utf-8")
        self.assertEqual(json.loads(u)["used"], 2)
        self.assertNotIn("비밀질문", u)
        self.assertEqual(sorted(p.name for p in server.STATE.iterdir()), ["chat_usage.json"])   # 대화는 어디에도 저장하지 않는다

    def test_concurrency_limit_429(self):
        self.on()
        gate, entered = threading.Event(), threading.Semaphore(0)

        def slow(prompt):
            entered.release()
            gate.wait(10)
            return "늦은 답"
        server.chat_cli_ask = slow
        results = []
        ts = [threading.Thread(target=lambda: results.append(self.ask())) for _ in range(2)]
        for t in ts:
            t.start()
        for _ in range(2):
            self.assertTrue(entered.acquire(timeout=10))
        code, res = self.ask()
        self.assertEqual((code, res.get("busy")), (429, True))
        gate.set()
        for t in ts:
            t.join(10)
        self.assertEqual(sorted(r[0] for r in results), [200, 200])
        self.assertEqual(json.loads((server.STATE / "chat_usage.json").read_text())["used"], 2)   # 동시 한도로 거절된 건 횟수를 쓰지 않는다
        server.chat_cli_ask = lambda p: "다시"
        self.assertEqual(self.ask(), (200, {"answer": "다시"}))                                    # 자리가 돌아온다

    def test_prompt_has_server_item_data_only(self):
        self.on()
        it, sg = ITEMS["RV089"], SUGG[ITEMS["RV089"]["tx"]]
        payload = {"id": "RV089", "question": "순변화가 왜 음수인가요?", "history": [{"q": "앞 질문", "a": "앞 답", "extra": "HISTORY_EXTRA"}],
                   "tx": "0x" + "ee" * 32, "swaps": "CLIENT_SWAPS_INJECT", "summary": "CLIENT_SUMMARY", "status": "arbitrage_validated"}
        self.assertEqual(self.ask(payload)[0], 200)
        (p,) = self.prompts
        for s in (it["tx"], it["sender"], it["to"], "0.257773740522594496 WETH", "603.355343 USDC", "-0.085850530284716164 msUSD",
                  "0.000009086450240287 ETH", "같은 자산·수량 미충족", "가격차 수익원: 확인 대기", "해당 없음", "순변화가 왜 음수인가요?",
                  "질문: 앞 질문", "답: 앞 답"):
            self.assertIn(s, p)
        self.assertEqual(sg["status"], "not_arbitrage")
        for s in ("ee" * 32, "CLIENT_SWAPS_INJECT", "CLIENT_SUMMARY", "HISTORY_EXTRA", "arbitrage_validated"):
            self.assertNotIn(s, p)
        self.assertTrue(p.index("[거래 자료") < p.index("[이전 대화") < p.index("[지금 질문"))
        self.assertTrue(p.rstrip().endswith("순변화가 왜 음수인가요?"))
        # 순환·순이익이 있는 건과 그 밖의 기록이 있는 건도 글로 들어간다
        rid = next(i for i, x in ITEMS.items() if SUGG[x["tx"]].get("money") and x["notes"] and not x.get("excluded"))
        self.ask({"id": rid, "question": "?"})
        self.assertTrue("찾은 순환: 출발 토큰" in self.prompts[-1] and "가스 뺀 순이익" in self.prompts[-1] and "그 밖의 기록:" in self.prompts[-1])

    def test_html_answer_is_returned_as_plain_string(self):
        self.on()
        self.answer = '<script>alert(1)</script><img src=x onerror=alert(2)>\n둘째 줄'
        code, res = self.ask()
        self.assertEqual((code, res), (200, {"answer": self.answer}))
        self.answer = "가" * (server.CHAT_ANSWER_MAX + 50)
        self.assertEqual(len(self.ask()[1]["answer"]), server.CHAT_ANSWER_MAX + 1)   # 길면 자르고 … 를 붙인다

    def test_cli_failures(self):
        self.on()

        def boom(p):
            raise RuntimeError("cli failed: secret detail")
        server.chat_cli_ask = boom
        code, res = self.ask()
        self.assertEqual(code, 502)
        self.assertNotIn("secret", json.dumps(res))

        def slow(p):
            raise TimeoutError
        server.chat_cli_ask = slow
        self.assertEqual(self.ask()[0], 504)

    def test_cli_call_is_isolated(self):
        """가짜 claude 로 실제 호출 경로를 돌린다: 인자, stdin 으로만 넘긴 질문, 빈 작업 폴더, 최소 환경 변수, 시간 초과."""
        server.chat_cli_ask = self.saved["ask"]
        rec = pathlib.Path(self.tmp.name) / "rec.json"
        fake = pathlib.Path(self.tmp.name) / "claude"
        fake.write_text(f"""#!{sys.executable}
import json, os, sys
stdin = sys.stdin.read()
json.dump({{"argv": sys.argv[1:], "env": dict(os.environ), "cwd": os.getcwd(), "files": os.listdir("."), "stdin": stdin}}, open({str(rec)!r}, "w"))
if "SLEEP_PLEASE" in stdin:
    import time; time.sleep(5)
print(json.dumps({{"type": "result", "subtype": "success", "is_error": False, "result": "<b>가짜</b> 답"}}))
""")
        fake.chmod(fake.stat().st_mode | stat.S_IXUSR)
        server.run_llm.CLAUDE = str(fake)
        os.environ["ANTHROPIC_API_KEY"] = "must-not-pass"
        try:
            self.on()
            code, res = self.ask({"id": "RV089", "question": "질문 본문"})
        finally:
            os.environ.pop("ANTHROPIC_API_KEY", None)
        self.assertEqual((code, res), (200, {"answer": "<b>가짜</b> 답"}))
        r = json.loads(rec.read_text())
        a = r["argv"]
        for flag in ("--print", "--safe-mode", "--strict-mcp-config", "--disable-slash-commands", "--no-chrome", "--no-session-persistence"):
            self.assertIn(flag, a)
        self.assertEqual(a[a.index("--tools") + 1], "")
        self.assertEqual(a[a.index("--setting-sources") + 1], "")
        self.assertEqual(a[a.index("--permission-mode") + 1], "dontAsk")
        self.assertEqual(a[a.index("--permission-prompts") + 1], "none")
        self.assertEqual(a[a.index("--system-prompt") + 1], server.CHAT_SYSTEM)
        self.assertTrue(all("질문 본문" not in x for x in a))          # 질문은 인자(ps 에 보임)가 아니라 stdin 으로
        self.assertIn("질문 본문", r["stdin"])
        self.assertEqual(r["files"], [])
        self.assertIn("radius-chat-", r["cwd"])
        self.assertFalse(pathlib.Path(r["cwd"]).exists())               # 임시 폴더는 지운다
        self.assertNotIn("ANTHROPIC_API_KEY", r["env"])
        self.assertNotIn("REVIEW_CHAT", r["env"])
        self.assertLessEqual(set(r["env"]) - {"PATH", "LANG", "HOME", "USER", "LOGNAME", "CLAUDE_CONFIG_DIR", "CLAUDE_CODE_MAX_OUTPUT_TOKENS",
                                              "CLAUDE_CODE_MAX_RETRIES", "DISABLE_AUTOUPDATER", "__CF_USER_TEXT_ENCODING", "PWD", "SHLVL", "_"}, set())
        self.assertEqual(r["env"]["PATH"], os.defpath)
        server.CHAT_TIMEOUT = 1
        self.assertEqual(self.ask({"id": "RV089", "question": "SLEEP_PLEASE"})[0], 504)

    def test_sandwich_item_uses_its_own_data_and_criterion(self):
        """샌드위치 건(SW###): 서버 쪽 review_sandwich.json 의 그 건 요약과 샌드위치 기준 시스템 프롬프트로 부른다."""
        sw = {it["id"]: it for it in json.loads((ROOT / "mockup-data" / "review_sandwich.json").read_text(encoding="utf-8"))["items"]}
        calls = []

        def ask(prompt, system=None):
            calls.append((prompt, system))
            return "샌드위치 답"
        server.chat_cli_ask = ask
        self.on()
        it = sw["SW001"]
        code, res = self.ask({"id": "SW001", "question": "앞뒤가 붙어 있나요?", "history": [{"q": "전", "a": "답"}]})
        self.assertEqual((code, res), (200, {"answer": "샌드위치 답"}))
        prompt, system = calls[0]
        self.assertEqual(system, server.CHAT_SYSTEM_SANDWICH)
        self.assertIn("돈을 벌었는지는 기준이 아닙니다", system)
        for want in ("샌드위치 후보 SW001", it["legs"][0]["tx"], it["legs"][-1]["tx"], "앞 거래 (공격자)", "피해자 1", "뒤 거래 (공격자)",
                     "판정기 제안: 샌드위치", "근거 8개", "라벨 기준 아님", "앞뒤가 붙어 있나요?", "질문: 전"):
            self.assertIn(want, prompt)
        self.assertEqual(self.ask({"id": "SW999", "question": "?"})[0], 404)
        self.assertEqual(len(calls), 1)
        # 지금 자료에는 Base 건이 없다. Base 건이 다시 들어오면 조각 줄이 붙는다 (같은 요약 함수)
        self.assertFalse([x for x in sw.values() if x["chain"] == "base"])
        base = dict(it, chain="base", flashblocks=dict(front=2, victims=[3], back=4, block=6))
        self.assertIn("추정 Flashblock 조각: 앞 2 · 피해자 [3] · 뒤 4", server.chat_sandwich_summary(base, {}))
        # 뒤 거래만 있는 건(앞 거래 없음): 사이 거래 수·되판 비율·손익 대신 앞 거래가 없다고 적는다
        br = next(x for x in sw.values() if not any(l["role"] == "front" for l in x["legs"]))
        self.assertEqual(self.ask({"id": br["id"], "question": "앞 거래가 있나요?"})[0], 200)
        text = calls[-1][0]
        for want in ("앞 거래: 없음 (피해자 앞에 같은 공격자의 거래가 없음", "피해자 1", "뒤 거래 (공격자)", "판정기 제안: 샌드위치 아님",
                     "근거 1개: 앞에서 산 만큼 되팖 미충족", "손익: 없음", br["legs"][0]["tx"], br["legs"][1]["tx"]):
            self.assertIn(want, text)
        for unwanted in ("되판 비율", "앞과 뒤 사이 거래", "앞 거래 (공격자)", "None"):
            self.assertNotIn(unwanted, text)
        # 손익 계산 못 한 샌드위치의 제안 이름, ETH 로 환산한 손익과 그 근거
        pu = next(x for x in sw.values() if x["suggestion"]["status"] == "sandwich_profit_unknown")
        self.assertEqual(self.ask({"id": pu["id"], "question": "?"})[0], 200)
        self.assertIn("판정기 제안: 샌드위치 (손익 계산 못 함, 모양은 맞음)", calls[-1][0])
        pe = next(x for x in sw.values() if x["profit"] and x["profit"]["eth"])
        self.assertEqual(self.ask({"id": pe["id"], "question": "?"})[0], 200)
        self.assertIn("ETH 로 환산한 가스 뺀 값", calls[-1][0])
        self.assertIn(pe["profit"]["eth"]["basis"], calls[-1][0])
        self.assertEqual(server.chat_argv(server.CHAT_SYSTEM_SANDWICH)[server.chat_argv().index("--system-prompt") + 1], server.CHAT_SYSTEM_SANDWICH)


if __name__ == "__main__":
    unittest.main()
