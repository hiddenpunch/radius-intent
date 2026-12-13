"""live_screen (실시간 판정): 300개 결과 재현, Alchemy 전송 계층, 입력 검증. 네트워크를 쓰지 않는다."""
import io
import json
import os
import pathlib
import shutil
import tempfile
import unittest
import urllib.error
from unittest import mock

import live_screen as ls

ROOT = pathlib.Path(__file__).resolve().parent.parent
MOCKUP = ROOT / "mockup-data"
KEY = "SECRET-KEY-must-never-appear"


def radius_data():
    for base in (ROOT, *ROOT.parents):
        if (base / "radius-data" / "direct_evidence" / "cache" / "responses").exists():
            return base / "radius-data"
    return None


RD = radius_data()


@unittest.skipUnless(RD, "radius-data 없음 (레포 밖 원문 캐시)")
class ReproducesBatchRows(unittest.TestCase):
    """300개 중 한 주소를 같은 종료 블록·같은 원문 캐시로 다시 판정하면 저장된 화면 행과 같아야 한다.
    다른 두 값은 정의상 다르다: direct_evidence.sha256 (검증기 결과 문서 전체의 해시: 300개 문서 vs 이 주소만의 문서),
    raw_source.file (원문 파일 위치: 캐시 경로). raw_source.sha256 은 같아야 한다."""

    @classmethod
    def setUpClass(cls):
        cls.screen = json.loads((MOCKUP / "screen_review.json").read_text(encoding="utf-8"))
        cls.direct = json.loads((MOCKUP / "direct_evidence.json").read_text(encoding="utf-8"))
        cls.liquidation = json.loads((MOCKUP / "liquidation.json").read_text(encoding="utf-8"))

    def run_one(self, address):
        row = next(a for a in self.screen["addresses"] if a["address"] == address)
        raw = RD / "random300" / "review-v3" / "raw" / f"{address}.json"
        if not raw.exists():
            self.skipTest("원문 없음: " + address)
        tmp = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, tmp)
        dest = tmp / "screen" / row["to_block"]
        dest.mkdir(parents=True)
        shutil.copy(raw, dest / raw.name)  # fetch 가 쓰기를 할 수 있어 radius-data 는 복사본으로만 읽는다
        steps = []
        res = ls.screen_address(address, n=self.direct["meta"]["n_per_target"], to_block=int(row["to_block"], 16),
                                verifier_to_block=self.direct["meta"]["to_block"], cache_dir=tmp,
                                rpc_cache=RD / "direct_evidence" / "cache", offline=True, progress=steps.append)
        return row, res, steps

    def check(self, address):
        row, res, steps = self.run_one(address)
        got = dict(res["screen_row"])
        self.assertEqual(got["raw_source"]["sha256"], row["raw_source"]["sha256"])
        self.assertEqual(got["direct_evidence"]["verifier"], row["direct_evidence"]["verifier"])
        self.assertEqual(got["direct_evidence"]["validated"], row["direct_evidence"]["validated"])
        self.assertEqual(got["liquidation"]["version"], row["liquidation"]["version"])     # sha256 은 문서가 달라 다르다
        self.assertEqual(got["liquidation"]["validated"], row["liquidation"]["validated"])
        for key in ("raw_source", "direct_evidence", "liquidation"):
            got.pop(key), row.pop(key)
        self.assertEqual(got, row)
        self.assertEqual(set(res["screen_row"]), set(self.screen["addresses"][0]))  # 모양: 화면 행의 키 전부
        self.assertEqual(res["direct"], self.direct["addresses"][address])
        for ep in res["direct"]["episodes"]:
            self.assertIn(ep["cycle"]["start_token"], res["tokens"])
        # 청산 판정: 일괄 결과(liquidation.json addresses)와 같은 모양·값. 청산 거래가 없으면 빈 항목
        empty = dict(transactions=0, counts={s: 0 for s in ls.lq.STATUSES}, episodes=[])
        self.assertEqual(res["liquidation"], self.liquidation["addresses"].get(address, empty))
        # 흐름 그래프: 일괄 자료(direct_flows.json)와 같은 줄. 토큰 표는 출처가 달라(수집 원문 하나) 모양만 본다
        flows = MOCKUP / "direct_flows.json"
        if flows.exists():
            batch = json.loads(flows.read_text(encoding="utf-8"))["addresses"][address]
            self.assertEqual(res["flows"]["rows"], batch["rows"])
            self.assertEqual(batch["hidden"], 0)
        self.assertEqual(len(res["flows"]["rows"]), res["direct"]["transactions"])
        for t, m in res["flows"]["tokens"].items():
            self.assertEqual(set(m), {"symbol", "decimals"}, t)
        meta = res["meta"]
        self.assertEqual(meta["requests"]["total"], 0)
        self.assertEqual(meta["requests"]["verifier_cache_misses"], 0)
        self.assertEqual(meta["cache"]["screen_raw"], "hit")
        self.assertIn("점수 계산", steps)
        self.assertIn(f"검증기 실행 ({res['direct']['transactions']}/{res['direct']['transactions']})", steps)
        return res

    def test_arbitrage_episode_address(self):
        res = self.check("0x5072824a11d8c4249be8600f2a611e2b30221381")
        self.assertEqual(res["screen_row"]["group"], "arbitrage_episode")
        self.assertGreaterEqual(res["direct"]["counts"]["arbitrage_validated"], 1)  # 개수는 check() 가 저장 결과와 대조한다

    def test_address_without_validated_episodes(self):
        res = self.check("0x9cbeb7ec4f0985d603891e6f1a93f70733a7bde4")
        self.assertFalse(res["screen_row"]["group"].startswith("arbitrage"))


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def http_error(code, body=b""):
    return urllib.error.HTTPError("https://example.invalid/" + KEY, code, "x", {}, io.BytesIO(body))


class TransportTest(unittest.TestCase):
    def transport(self, answers, **kw):
        calls = []

        def opener(request, timeout):
            calls.append(json.loads(request.data))
            a = answers.pop(0)
            if isinstance(a, BaseException):
                raise a
            return FakeResponse(json.dumps(a).encode())
        t = ls.Transport(KEY, opener=opener, sleep=lambda s: None, **kw)
        return t, calls

    def test_retries_rate_limit_then_succeeds_and_counts_methods(self):
        t, calls = self.transport([http_error(429), {"jsonrpc": "2.0", "id": 1, "error": {"code": 429}},
                                   {"jsonrpc": "2.0", "id": 1, "result": "0x10"}])
        self.assertEqual(t.call("eth_blockNumber", []), "0x10")
        self.assertEqual(len(calls), 3)
        self.assertEqual(t.retried, 2)
        self.assertEqual(t.counts["eth_blockNumber"], 3)

    def test_persistent_rate_limit_is_readable_error_without_key(self):
        t, _ = self.transport([http_error(429)] * 3, retries=2)
        with self.assertRaises(ls.LiveError) as ctx:
            t.call("eth_getCode", ["0x" + "1" * 40, "latest"])
        self.assertEqual(ctx.exception.kind, "rate_limit")
        self.assertIn("요청 한도", str(ctx.exception))
        self.assertNotIn(KEY, str(ctx.exception) + repr(t))

    def test_timeout_is_network_error(self):
        t, _ = self.transport([TimeoutError(), urllib.error.URLError("down " + KEY)], retries=1)
        with self.assertRaises(ls.LiveError) as ctx:
            t.call("eth_getCode", ["0x" + "1" * 40, "latest"])
        self.assertEqual(ctx.exception.kind, "network")
        self.assertNotIn(KEY, str(ctx.exception))

    def test_bad_key_stops_without_retry(self):
        t, calls = self.transport([http_error(401, b"invalid api key")])
        with self.assertRaises(ls.LiveError) as ctx:
            t.call("eth_getCode", ["0x" + "1" * 40, "latest"])
        self.assertEqual((ctx.exception.kind, len(calls)), ("config", 1))

    def test_plan_refusal_returns_error_body_like_verifier(self):
        t, _ = self.transport([http_error(400, b"bad range")])
        body = json.loads(t.post(dict(jsonrpc="2.0", id=1, method="eth_getLogs", params=[{}])))
        self.assertEqual(body["error"]["code"], "http_400")


class KeyAndKindTest(unittest.TestCase):
    def test_key_order_env_then_env_file_then_repo(self):
        with tempfile.TemporaryDirectory() as d:
            f = pathlib.Path(d) / "x.env"
            f.write_text("OTHER=1\nALCHEMY_API_KEY=from-file\n")
            with mock.patch.dict(os.environ, {"ALCHEMY_API_KEY": "from-env", "RADIUS_ENV_FILE": str(f)}):
                self.assertEqual(ls.api_key(), "from-env")
            with mock.patch.dict(os.environ, {"ALCHEMY_API_KEY": "", "RADIUS_ENV_FILE": str(f)}):
                self.assertEqual(ls.api_key(), "from-file")
            with mock.patch.dict(os.environ, {"ALCHEMY_API_KEY": "", "RADIUS_ENV_FILE": str(f) + ".missing"}):
                with self.assertRaises(ls.LiveError) as ctx:
                    ls.api_key()
                self.assertEqual(ctx.exception.kind, "config")

    def test_code_kind(self):
        self.assertEqual(ls.code_kind("0x"), "eoa")
        self.assertEqual(ls.code_kind(None), "eoa")
        self.assertEqual(ls.code_kind("0xef0100" + "ab" * 20), "eip7702")  # 위임한 EOA 는 판정 대상
        self.assertEqual(ls.code_kind("0x6080604052"), "contract")


class FakeTransport:
    """메서드별 고정 응답. 받은 요청을 센다."""
    def __init__(self, answers):
        self.answers, self.counts = answers, __import__("collections").Counter()
        self.http_requests = self.retried = 0

    def call(self, method, params):
        self.counts[method] += 1
        return self.answers[method]

    def post(self, payload):
        raise AssertionError("검증기 단계까지 가면 안 됨")


class OnlineFlowGuards(unittest.TestCase):
    BLOCK = {"number": hex(53300000), "timestamp": hex(1762900000)}

    def test_input_validation(self):
        for bad in ("0x123", "0x" + "g" * 40, "abc", "0x" + "1" * 41):
            with self.assertRaises(ls.LiveError) as ctx:
                ls.screen_address(bad, transport=FakeTransport({}))
            self.assertEqual(ctx.exception.kind, "input")

    def test_contract_is_rejected_before_collecting(self):
        t = FakeTransport({"eth_getBlockByNumber": self.BLOCK, "eth_getCode": "0x6080"})
        with tempfile.TemporaryDirectory() as d, self.assertRaises(ls.LiveError) as ctx:
            ls.screen_address("0x" + "ab" * 20, transport=t, cache_dir=d)
        self.assertEqual(ctx.exception.kind, "contract")
        self.assertEqual(dict(t.counts), {"eth_getBlockByNumber": 1, "eth_getCode": 1})

    def test_address_without_history(self):
        t = FakeTransport({"eth_getBlockByNumber": self.BLOCK, "eth_getCode": "0x", "eth_getTransactionCount": "0x0",
                           "alchemy_getAssetTransfers": {"transfers": []}})
        steps = []
        with tempfile.TemporaryDirectory() as d, self.assertRaises(ls.LiveError) as ctx:
            ls.screen_address("0x" + "ab" * 20, transport=t, cache_dir=d, progress=steps.append)
        self.assertEqual(ctx.exception.kind, "no_history")
        self.assertEqual(t.counts["eth_getCode"], 1)  # 주소 확인과 수집이 같은 요청을 한 번만 보낸다
        self.assertEqual(t.counts["alchemy_getAssetTransfers"], 2)
        self.assertIn("거래 목록 수집 중 (송신 1쪽 · 수신 1쪽, 1쪽 최대 1,000건)", steps)


if __name__ == "__main__":
    unittest.main()
