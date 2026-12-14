"""live_tx (거래 한 건 실시간 판정): 입력 검증, 없는 거래·확정 전 거래, 검증기 결과·흐름 자료 모양, 캐시. 네트워크는 가짜."""
import io
import json
import pathlib
import tempfile
import unittest

import direct_evidence as de
import live_tx as lt
import review_items as ri

KEY = "SECRET-KEY-must-never-appear"
H = "0x" + "1a" * 32
SENDER = "0x" + "ab" * 20
RECIPIENT = "0x" + "cd" * 20
TOKEN = "0x" + "ee" * 20
BLOCK = 53300000
TRANSFER = de.topic("Transfer(address,address,uint256)")


def word(v):
    return hex(v)[2:].rjust(64, "0")


def abi_symbol(s):
    data = s.encode().hex()
    return "0x" + word(32) + word(len(s)) + data.ljust(64, "0")


def receipt(status=1, logs=None, block=BLOCK):
    if logs is None:
        logs = [dict(address=TOKEN, topics=[TRANSFER, "0x" + SENDER[2:].rjust(64, "0"), "0x" + RECIPIENT[2:].rjust(64, "0")],
                     data="0x" + word(815000080), logIndex="0x6", transactionHash=H, blockNumber=hex(block))]
    return {"transactionHash": H, "from": SENDER, "to": TOKEN, "status": hex(status), "blockNumber": hex(block),
            "transactionIndex": "0x8", "gasUsed": hex(50000), "effectiveGasPrice": hex(10_000_000), "l1Fee": hex(1000),
            "logs": logs}


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Chain:
    """Alchemy 대신: 요청 본문(JSON-RPC)을 보고 고정 응답을 돌려준다. 받은 요청을 적는다."""

    def __init__(self, rcpt, safe=BLOCK + 100):
        self.rcpt, self.safe, self.seen = rcpt, safe, []

    def answer(self, method, params):
        if method == "eth_getTransactionReceipt":
            return self.rcpt
        if method == "eth_getBlockByNumber" and params[0] == "safe":
            return {"number": hex(self.safe), "timestamp": hex(1765700000)}
        if method == "eth_getBlockByNumber":
            return {"number": params[0], "timestamp": hex(1765699000),
                    "transactions": [{"hash": H, "from": SENDER, "to": TOKEN, "value": "0x0", "input": "0xa9059cbb"},
                                     {"hash": "0x" + "2b" * 32, "from": RECIPIENT, "to": TOKEN, "value": "0x5", "input": "0x"}]}
        if method == "eth_call" and params[0]["to"] == TOKEN:
            return abi_symbol("TOK") if params[0]["data"] == ri.SYMBOL else "0x" + word(6)
        raise AssertionError(f"예상하지 못한 요청 {method} {params}")

    def opener(self, request, timeout):
        body = json.loads(request.data)
        self.seen.append(body["method"])
        return FakeResponse(json.dumps(dict(jsonrpc="2.0", id=body["id"],
                                            result=self.answer(body["method"], body["params"]))).encode())

    def transport(self):
        return lt.ls.Transport(KEY, opener=self.opener, sleep=lambda s: None)


class LiveTxTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cache = pathlib.Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def cached(self):
        return sorted(p.name for p in (self.cache / "rpc" / "responses").glob("*.json")) if (self.cache / "rpc").exists() else []

    def test_input_validation(self):
        for bad in ("0x123", "0x" + "g" * 64, "0x" + "1" * 40, "", "1a" * 32):
            with self.assertRaises(lt.ls.LiveError) as ctx:
                lt.analyze_tx(bad, transport=Chain(None).transport(), cache_dir=self.cache)
            self.assertEqual(ctx.exception.kind, "input")

    def test_plain_transfer_is_not_arbitrage_with_flow_and_seven_gates(self):
        chain, steps = Chain(receipt()), []
        res = lt.analyze_tx(H.upper().replace("0X", "0x"), transport=chain.transport(), cache_dir=self.cache,
                            progress=steps.append)
        self.assertEqual((res["found"], res["final"], res["status"]), (True, True, "not_arbitrage"))
        tx = res["tx"]
        self.assertEqual((tx["hash"], tx["block"], tx["from"], tx["to"], tx["success"]), (H, BLOCK, SENDER, TOKEN, True))
        self.assertEqual(tx["time"], "2025-12-14T07:56:40Z")
        self.assertEqual((tx["gas_fee_wei"], tx["gas_fee_eth"]), (str(50000 * 10_000_000 + 1000), "0.0000005"))   # 12자리까지 (episode_row 의 gas_eth 와 같은 표기)
        self.assertEqual((tx["token_transfers"], tx["swaps"], tx["logs"], tx["value_eth"]), (1, 0, 1, "0"))
        ep = res["episode"]
        self.assertEqual([g["id"] for g in ep["gates"]], list(de.GATE_ORDER))
        gates = {g["id"]: g["status"] for g in ep["gates"]}
        self.assertEqual(gates["successful_execution"], "met")
        self.assertEqual(gates["distinct_markets"], "not_met")
        self.assertEqual(ep["reasons"], ["no_swap"])
        self.assertIsNone(ep["money"]["net"])
        self.assertTrue(all("detail" in g for g in ep["gates"]))
        # 흐름 그래프: 주소 실시간 판정의 거래 줄과 같은 모양 (스왑이 없으면 토큰 이동)
        rows = res["flows"]["rows"]
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["tx"], rows[0]["verdict"], rows[0]["time"]), (H, "not_arbitrage", tx["time"]))
        self.assertEqual(rows[0]["f"]["transfers"], [dict(i=6, token=TOKEN, sender=SENDER, recipient=RECIPIENT, raw="815000080")])
        self.assertEqual(res["tokens"], {TOKEN: {"symbol": "TOK", "decimals": 6}})
        self.assertEqual(res["flows"]["tokens"], res["tokens"])
        # 요청: 캐시 없는 확인(영수증·safe 블록) + 검증기(영수증·블록) + 토큰 2
        m = res["meta"]
        self.assertEqual(m["requests"]["by_method"], {"eth_getTransactionReceipt": 2, "eth_getBlockByNumber": 2, "eth_call": 2})
        self.assertEqual(m["requests"]["verifier_cache_misses"], 4)
        self.assertEqual((m["block"], m["safe_block"], m["versions"]["verifier"]), (BLOCK, BLOCK + 100, de.VERSION))
        self.assertIn("data-pipeline/live_tx.py", m["code_sha256"])
        self.assertEqual(steps, ["거래 확인", "검증기 실행", "결과 정리"])
        self.assertNotIn(KEY, json.dumps(res))
        # 같은 거래를 다시: 확인 두 건만 네트워크, 나머지는 캐시
        again = lt.analyze_tx(H, transport=Chain(receipt()).transport(), cache_dir=self.cache)
        self.assertEqual(again["meta"]["requests"]["by_method"], {"eth_getTransactionReceipt": 1, "eth_getBlockByNumber": 1})
        self.assertEqual(again["meta"]["requests"]["verifier_cache_misses"], 0)
        self.assertEqual({k: again[k] for k in ("status", "tx", "episode", "flows")}, {k: res[k] for k in ("status", "tx", "episode", "flows")})
        # 캐시만으로도 같은 결과 (offline)
        off = lt.analyze_tx(H, cache_dir=self.cache, offline=True)
        self.assertEqual((off["status"], off["episode"]), (res["status"], res["episode"]))

    def test_reverted_transaction(self):
        res = lt.analyze_tx(H, transport=Chain(receipt(status=0, logs=[])).transport(), cache_dir=self.cache)
        self.assertEqual(res["status"], "not_arbitrage")
        self.assertFalse(res["tx"]["success"])
        self.assertEqual(res["episode"]["gates"][0], dict(res["episode"]["gates"][0], id="successful_execution", status="not_met"))
        self.assertEqual(res["episode"]["reasons"], ["reverted"])
        self.assertIsNone(res["flows"]["rows"][0]["f"])   # 그릴 것 없음

    def test_unknown_hash_is_a_clear_status_and_not_cached(self):
        chain = Chain(None)
        res = lt.analyze_tx(H, transport=chain.transport(), cache_dir=self.cache)
        self.assertEqual((res["found"], res["status"]), (False, "not_found"))
        self.assertIn("찾지 못했습니다", res["message"])
        self.assertEqual(chain.seen, ["eth_getTransactionReceipt"])
        self.assertEqual(self.cached(), [])

    def test_block_after_safe_is_not_final_and_not_cached(self):
        chain = Chain(receipt(), safe=BLOCK - 1)
        res = lt.analyze_tx(H, transport=chain.transport(), cache_dir=self.cache)
        self.assertEqual((res["found"], res["final"], res["status"]), (False, False, "not_final"))
        self.assertIn("확정 전", res["message"])
        self.assertEqual(chain.seen, ["eth_getTransactionReceipt", "eth_getBlockByNumber"])
        self.assertEqual(self.cached(), [])


if __name__ == "__main__":
    unittest.main()
