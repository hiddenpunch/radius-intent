"""screen_addresses 의 변환·근거 계산을 네트워크 없이 확인한다."""
import io, itertools, json, pathlib, tempfile, unittest, urllib.error
from unittest import mock

import screen_addresses as sa

A = "0x00000000000000000000000000000000000000aa"
POOL = "0x00000000000000000000000000000000000000bb"
ROUTER = "0x00000000000000000000000000000000000000cc"
BOB = "0x00000000000000000000000000000000000000d1"
CAROL = "0x00000000000000000000000000000000000000d2"
X = "0x1234" + "0" * 33 + "abc"  # 진짜 상대
FAKE = "0x1234" + "f" * 33 + "abc"  # 앞 4·끝 3자리가 같은 위장 주소
USDC = "0x833589fcd6edb6e08f4c7c32d4f71b54bda02913"
WETH = "0x4200000000000000000000000000000000000006"
TKN = "0x00000000000000000000000000000000000000e1"
TKN2 = "0x00000000000000000000000000000000000000e2"  # TKN 과 심볼만 같은 다른 컨트랙트


def t(h, ts, cat, frm, to, raw, asset="ETH", dec="0x12", con=None, block=1):
    return {"hash": h, "category": cat, "from": frm, "to": to, "asset": asset, "value": None, "blockNum": hex(block),
            "rawContract": {"value": hex(raw), "decimal": dec, "address": con}, "metadata": {"blockTimestamp": ts}}


def ts(day, hour=0):
    return f"2026-10-{day:02d}T{hour:02d}:00:00.000Z"


def data(out, inc, truncated=(False, False), **kw):
    return {"address": A, "nonce": len(out), "code": "0x", "out": out, "in": inc,
            "truncated": {"out": truncated[0], "in": truncated[1]}, **kw}


def token_send(h, when, recipients, block=1, con=USDC, sym="USDC"):
    """A 가 토큰 컨트랙트(기본 USDC)를 불러 받는 사람들에게 보낸 거래."""
    return [t(h, when, "external", A, con, 0, block=block)] + \
        [t(h, when, "erc20", A, p, 10**6, sym, "0x6", con, block) for p in recipients]


class ToRows(unittest.TestCase):
    def test_own_swap_and_incoming(self):
        d = {"address": A, "code": "0x",
             "out": [t("0x1", "2026-10-25T00:00:00.000Z", "external", A, POOL, 10**17),
                     t("0x1", "2026-10-25T00:00:00.000Z", "erc20", A, POOL, 5 * 10**6, "USDC", "0x6", USDC)],
             "in": [t("0x1", "2026-10-25T00:00:00.000Z", "erc20", POOL, A, 6 * 10**6, "USDC", "0x6", USDC),
                    t("0x2", "2026-10-25T01:00:00.000Z", "external", POOL, A, 10**16)]}
        rows = sa.to_rows(d)
        self.assertEqual([r["h"] for r in rows], ["0x1", "0x2"])
        own, inc = rows
        self.assertTrue(own["out"])
        self.assertEqual(own["m"], "swap")  # 기준 자산끼리 오가면 방향 없이 swap 으로 근사
        self.assertEqual(own["wei"], str(10**17))
        self.assertEqual(sorted(own["tok"]), [["+", "USDC", 6.0], ["-", "USDC", 5.0]])
        self.assertFalse(inc["out"])
        self.assertEqual(inc["peer"], POOL)

    def test_same_token_gain_flag(self):
        d = {"address": A, "code": "0x", "out": [], "in": []}
        rows = [dict(t="2026-10-25T00:00:00", out=True, m="swap", wei="0", peer=POOL, pn="", pc=False,
                     tok=[["-", "USDC", 5.0], ["+", "USDC", 5.2]],
                     tok_raw=[["-", USDC, "5000000", POOL], ["+", USDC, "5200000", POOL]], ok=True, h="0x1")]
        f = sa.extra_flags(rows, d)
        self.assertEqual(f["same_token_gain_txs"], 1)

    def gain(self, lines):
        d = data([t("0x1", ts(25), "external", A, ROUTER, 0)] + [x for x in lines if x["from"] == A],
                 [x for x in lines if x["to"] == A])
        return sa.extra_flags(sa.to_rows(d), d).get("same_token_gain_txs")

    def test_same_symbol_other_contract_is_not_gain(self):
        self.assertIsNone(self.gain([t("0x1", ts(25), "erc20", A, POOL, 5, "TKN", "0x0", TKN),
                                     t("0x1", ts(25), "erc20", POOL, A, 6, "TKN", "0x0", TKN2)]))
        self.assertEqual(self.gain([t("0x1", ts(25), "erc20", A, POOL, 5, "TKN", "0x0", TKN),
                                    t("0x1", ts(25), "erc20", POOL, A, 6, "TKN", "0x0", TKN)]), 1)

    def test_zero_raw_difference_is_not_gain(self):
        # float 로는 0.1 + 0.2 - 0.3 > 0 이 되지만 raw 정수 차액은 0
        self.assertIsNone(self.gain([t("0x1", ts(25), "erc20", A, POOL, 1, "TKN", "0x1", TKN),
                                     t("0x1", ts(25), "erc20", A, POOL, 2, "TKN", "0x1", TKN),
                                     t("0x1", ts(25), "erc20", POOL, A, 3, "TKN", "0x1", TKN)]))

    def test_token_send_peer_is_recipient(self):
        one = sa.to_rows(data(token_send("0x1", ts(25), [BOB]), []))[0]
        self.assertEqual(one["peer"], BOB)
        batch = sa.to_rows(data(token_send("0x1", ts(25), [BOB, CAROL]), []))[0]
        self.assertEqual(batch["peer"], USDC)  # 일괄 송금은 컨트랙트로 둔다

    def test_base_asset_in_is_sell(self):
        d = data([t("0x1", ts(25), "external", A, ROUTER, 0), t("0x1", ts(25), "erc20", A, POOL, 5, "TKN", "0x0", TKN)],
                 [t("0x1", ts(25), "erc20", POOL, A, 10**6, "USDC", "0x6", USDC)])
        r = sa.to_rows(d)[0]
        self.assertEqual(r["m"], sa.SELL_M)
        self.assertEqual(r["peer"], ROUTER)

    def test_eth_back_marks_token_only_sell(self):
        out = [t("0x1", ts(25), "external", A, ROUTER, 0), t("0x1", ts(25), "erc20", A, POOL, 5, "TKN", "0x0", TKN)]
        r = sa.to_rows(data(out, [], eth_back={"0x1": str(7 * 10**15)}))[0]
        self.assertEqual((r["m"], r["eth_back"], r["wei"], r["peer"]), (sa.SELL_M, str(7 * 10**15), "0", ROUTER))
        for back in ("0", None):  # 돌려받은 ETH 가 없거나 판단 불가면 토큰 송금
            r = sa.to_rows(data(out, [], eth_back={"0x1": back}))[0]
            self.assertEqual((r["m"], r["peer"]), ("", POOL))

    def test_delegated_code(self):
        d = {"address": A, "code": "0xef0100" + "11" * 20, "out": [], "in": []}
        self.assertEqual(sa.extra_flags([], d)["code"], "eip7702_delegated")


class Screen(unittest.TestCase):
    def relay_case(self):
        """송신 목록은 10일부터만 있고(잘림), 수신 목록은 9일의 내 스왑 수령분과 5일의 위장 주소 0원 송금까지 있다."""
        out = [t(f"0xa{i}", ts(10, i), "external", A, X, 10**16) for i in range(3)]
        inc = [t(f"0xb{i}", ts(9, 12 + i), "erc20", POOL, A, 10**6, "USDC", "0x6", USDC) for i in range(3)]
        inc.append(t("0xc0", ts(5), "erc20", FAKE, A, 0, "USDT", "0x6", TKN))
        return data(out, inc, truncated=(True, False))

    def test_fake_incoming_outside_window_not_used_for_relay(self):
        d = self.relay_case()
        self.assertTrue(sa.bp.rule_results(sa.to_rows(d), "test_relay")["relay"]["hit"])  # 자르지 않으면 가짜 수신으로 걸린다
        res = sa.screen(A, d)
        self.assertFalse(res["rules"]["relay"]["hit"])
        self.assertEqual((res["common_start"], res["cut_rows"]), ("2026-10-10T00:00:00", 4))
        self.assertEqual(res["unevaluable"], ["cycle (브리지 식별 불가)"])

    def test_lookalike_uses_all_incoming(self):
        res = sa.screen(A, self.relay_case())
        self.assertTrue(res["rules"]["lookalike"]["hit"])
        self.assertIn("위장 주소 접촉", res["reason_codes"])

    def test_alternating_swaps_roundtrip(self):
        out, inc = [], []
        for i in range(30):
            h, when = f"0x{i:02x}", f"2026-10-{1 + i // 10:02d}T{i % 10:02d}:00:00.000Z"
            if i % 2 == 0:  # ETH 내고 TKN 받음 = 매수
                out.append(t(h, when, "external", A, ROUTER, 10**16))
                inc.append(t(h, when, "erc20", POOL, A, 5, "TKN", "0x0", TKN))
            else:  # TKN 내고 WETH 받음 = 매도
                out += [t(h, when, "external", A, ROUTER, 0), t(h, when, "erc20", A, POOL, 5, "TKN", "0x0", TKN)]
                inc.append(t(h, when, "erc20", POOL, A, 10**16, "WETH", "0x12", WETH))
        res = sa.screen(A, data(out, inc))
        self.assertTrue(res["rules"]["roundtrip"]["hit"])
        self.assertEqual(res["rules"]["verdict"], "왕복 스왑 봇")


class Fetch(unittest.TestCase):
    def test_extends_shorter_side_and_fills_eth_back(self):
        class Fake:
            def transfers(self, addr, direction, page_key=None):
                if direction == "toAddress":
                    return [t("0x9", ts(1), "erc20", POOL, A, 1, "TKN", "0x0", TKN, block=1)], "more"
                if page_key is None:  # 송신 첫 페이지는 20일에서 끝남 → 이어 받음
                    return (token_send("0x1", ts(20), [POOL], 20, TKN, "TKN")
                            + token_send("0x2", ts(20), [POOL], 20, TKN, "TKN")), "p2"
                return token_send("0x3", ts(10), [POOL], 10, TKN, "TKN"), None

            def call(self, method, params):
                if method == "eth_getBalance":
                    return {hex(9): "0x64", hex(10): "0x6e"}[params[1]]
                return {"eth_getTransactionCount": "0x3", "eth_getCode": "0x",
                        "eth_getTransactionReceipt": {"gasUsed": "0x2", "effectiveGasPrice": "0x5", "l1Fee": "0x1"}}[method]

        with tempfile.TemporaryDirectory() as tmp:
            d = sa.fetch(Fake(), A, pathlib.Path(tmp))
            self.assertEqual(d["pages"], {"out": 2, "in": 1})
            self.assertEqual(d["truncated"], {"out": False, "in": True})
            # 0x1·0x2 는 같은 블록이라 판단 불가, 0x3 은 (110 - 100) + (2*5 + 1)
            self.assertEqual(d["eth_back"], {"0x1": None, "0x2": None, "0x3": "21"})
            self.assertEqual(json.loads((pathlib.Path(tmp) / f"{A}.json").read_text())["eth_back"], d["eth_back"])
            self.assertEqual(sa.common_start(d), "2026-10-01T00:00:00")

    def test_base_asset_only_send_is_not_sell_candidate(self):
        usdc = sa.to_rows(data(token_send("0x1", ts(1), [POOL]), []))[0]
        tkn = sa.to_rows(data(token_send("0x2", ts(1), [POOL], 1, TKN, "TKN"), []))[0]
        self.assertFalse(sa.is_sell_candidate(usdc))  # USDC 만 나감: 토큰 매도로 보지 않는다
        self.assertTrue(sa.is_sell_candidate(tkn))

    def test_permission_403_stops_without_retry(self):
        err = urllib.error.HTTPError("u", 403, "Forbidden", {}, io.BytesIO(b'{"error":"BASE_MAINNET is not enabled for this app"}'))
        with mock.patch.object(sa.urllib.request, "urlopen", side_effect=err) as op, mock.patch.object(sa.time, "sleep"):
            with self.assertRaises(SystemExit):
                sa.Alchemy("k").call("eth_getCode", [A, "latest"])
        self.assertEqual(op.call_count, 1)


class Reasons(unittest.TestCase):
    def test_no_signal_has_no_reasons(self):
        res = {"rules": {"verdict": "판정 보류", "lookalike": {"hit": False}}, "flags": {}}
        self.assertEqual(sa.reasons(res), [])

    def test_codes_and_text(self):
        res = {"rules": {"verdict": "왕복 스왑 봇", "lookalike": {"hit": True, "n": 3}},
               "flags": {"high_frequency": True, "out_per_day": 120.0}}
        codes = [c for c, _ in sa.reasons(res)]
        self.assertEqual(codes, ["규칙: 왕복 스왑 봇", "고빈도 송신", "위장 주소 접촉"])

    def test_allday_reason(self):
        res = {"rules": {"verdict": "판정 보류", "lookalike": {"hit": False}, "allday": {"hit": True, "even": 0.95}}, "flags": {}}
        self.assertEqual(sa.reasons(res), [("24시간 고른 활동", "24시간 고른 활동 (시간대 균등도 0.95)")])

    def test_summary_counts_errors(self):
        self.assertIn("· 오류 2개", sa.summary_md([], [], 2).splitlines()[2])



class HighFrequency(unittest.TestCase):
    def rows(self, per_day):  # 날짜별 송신 건수 → 송신 행
        return [dict(t=f"2026-10-{d:02d}T{i // 60 % 24:02d}:{i % 60:02d}:00", out=True, m="", wei="1", peer=POOL, pn="",
                     pc=False, tok=[], tok_raw=[], ok=True, h=f"0x{d:02d}{i:04d}") for d, n in per_day for i in range(n)]

    def test_burst_day_in_long_history_is_caught(self):
        rows = self.rows([(1, 2), (2, 120), (28, 2)])  # 평균은 하루 5건쯤이지만 10/02 하루 120건
        f = sa.extra_flags(rows, {"code": "0x"})
        self.assertTrue(f["high_frequency"])
        self.assertEqual((f["max_day"], f["max_day_out"]), ("2026-10-02", 120))
        self.assertLess(f["out_per_day"], 100)

    def test_spread_out_activity_is_not_caught(self):
        f = sa.extra_flags(self.rows([(d, 60) for d in range(1, 11)]), {"code": "0x"})
        self.assertNotIn("high_frequency", f)
        self.assertEqual(f["busy_days"], 0)

    def test_busy_days_counts_days_at_threshold(self):
        f = sa.extra_flags(self.rows([(1, 100), (2, 99), (3, 150), (4, 1)]), {"code": "0x"})
        self.assertEqual(f["busy_days"], 2)  # 100건인 날은 들어가고 99건인 날은 빠진다
        self.assertEqual((f["max_day"], f["max_day_out"]), ("2026-10-03", 150))

    def test_busy_days_in_reason_text(self):
        f = sa.extra_flags(self.rows([(1, 2), (2, 120), (28, 2)]), {"code": "0x"})
        res = {"rules": {"verdict": "판정 보류", "lookalike": {"hit": False}}, "flags": f}
        self.assertEqual(sa.reasons(res)[0], ("고빈도 송신", f"고빈도 송신 (하루 최대 120건 2026-10-02, 100건 이상인 날 1일, "
                                                    f"평균 {f['out_per_day']}건)"))

def judged(verdict="판정 보류", hits=(), **flags):
    """rules 의 hit 와 flags 만 채운 screen() 결과 모양."""
    rules = {k: {"hit": k in hits} for k in ("allday", "roundtrip", "relay", "lookalike")}
    return {"rules": {"verdict": verdict, **rules}, "flags": flags}


class Level(unittest.TestCase):
    ALL = dict(high_frequency=True, busy_days=3, one_contract_repeat=True, top_peer=POOL)

    def test_full_automation_without_direct_is_only_suspect(self):
        name, s = sa.level(judged("왕복 스왑 봇", ("allday", "roundtrip"), **self.ALL))
        self.assertEqual(s["automation"], {"activity": 1, "concentration": 1, "pattern": 1, "total": 3})
        self.assertEqual((name, s["direct"]), ("자동화 의심", []))

    def test_direct_evidence_is_arbitrage(self):
        name, s = sa.level(judged(same_token_gain_txs=1))
        self.assertEqual(name, "아비트라지 봇 (정황 강함)")
        self.assertEqual((s["direct"], s["automation"]["total"]), (["한 거래 안 같은 토큰 순증가"], 0))
        self.assertEqual(s["unevaluable_direct"], ["cycle"])

    def test_activity_signals_count_once(self):
        _, s = sa.level(judged(hits=("allday",), high_frequency=True, busy_days=5))
        self.assertEqual(s["automation"]["activity"], 1)
        self.assertEqual(s["automation"]["total"], 1)
        for one in (judged(high_frequency=True), judged(busy_days=2), judged(hits=("allday",))):
            self.assertEqual(sa.level(one)[1]["automation"]["activity"], 1)
        self.assertEqual(sa.level(judged(busy_days=1))[1]["automation"]["activity"], 0)  # 하루만 몰린 것은 반복이 아니다

    def test_bundler_gets_no_concentration(self):
        for ep in sorted(sa.ENTRYPOINTS) + ["0x4337" + "0" * 36]:
            name, s = sa.level(judged(high_frequency=True, one_contract_repeat=True, top_peer=ep))
            self.assertEqual(s["automation"]["concentration"], 0)
            self.assertIn("ERC-4337 번들러", s["tags"])
            self.assertEqual(name, "근거 부족")  # 활동 강도 1점뿐

    def test_tags_only_is_insufficient(self):
        name, s = sa.level(judged("주소 위장 공격", ("relay", "lookalike")))
        self.assertEqual(name, "근거 부족")
        self.assertEqual(s["tags"], ["거래소 중계 지갑", "주소 위장 공격", "위장 주소 접촉(피해 쪽)"])
        self.assertEqual(s["automation"]["total"], 0)

    def test_automation_never_reaches_arbitrage(self):
        # 보조 점수·태그를 어떻게 조합해도 직접 근거 없이는 아비트라지 단계가 나오지 않는다
        names = ("allday", "roundtrip", "relay", "lookalike")
        for hits in itertools.chain.from_iterable(itertools.combinations(names, n) for n in range(5)):
            for peer in (POOL, "0x0000000071727de22e5e9d8baf0edac6f37da032"):
                name, _ = sa.level(judged("주소 위장 공격", hits, **{**self.ALL, "top_peer": peer}))
                self.assertNotEqual(name, sa.LEVELS[0])

    def test_screen_adds_level_and_keeps_group(self):
        res = sa.screen(A, Screen().relay_case())
        self.assertEqual((res["level"], res["group"]), ("근거 부족", "pattern"))  # 위장 주소 접촉만으로는 OR 기준에서만 걸린다
        self.assertEqual(res["score"]["tags"], ["위장 주소 접촉(피해 쪽)"])


class Summary(unittest.TestCase):
    def test_public_summary_masks_addresses(self):
        r = {"address": X, "group": "pattern", "nonce": 1, "records": 2, "outgoing": 1, "span_days": 1.0,
             "reason_codes": ["고빈도 송신"], "reasons": ["고빈도 송신"], "rules": {"verdict": "판정 보류"}, "level": "근거 부족"}
        full, masked = sa.summary_md([r], [r]), sa.summary_md([r], [r], mask=True)
        self.assertIn(X, full)
        self.assertNotIn(X, masked)
        self.assertIn(X[:6] + "…" + X[-4:], masked)

    def test_level_table_first_and_rep_column(self):
        r = {"address": X, "group": "pattern", "nonce": 1, "records": 2, "outgoing": 1, "span_days": 1.0,
             "reason_codes": ["고빈도 송신"], "reasons": ["고빈도 송신"], "rules": {"verdict": "판정 보류"}, "level": "자동화 의심"}
        body = sa.summary_md([r], [r], mask=True)
        self.assertLess(body.index("## 단계별 개수"), body.index("## 판정 이유별 개수"))
        self.assertIn("| 자동화 의심 | 1 |", body)
        self.assertIn("| 아비트라지 봇 (정황 강함) | 0 |", body)
        self.assertIn(f"| 판정 나옴 | 자동화 의심 | `{X[:6]}…{X[-4:]}` |", body)

if __name__ == "__main__":
    unittest.main()
