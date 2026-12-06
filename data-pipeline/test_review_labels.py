"""review_labels: 입력 검증, CSV 왕복, 검토자별 최신 기록·충돌, 라벨 기준 문서 고정."""
import pathlib
import tempfile
import unittest

import evaluate_answer_set as ev
import review_labels as rl

TX = "0x" + "ab" * 32


def body(**kw):
    b = dict(tx_hash=TX, label="arbitrage", liquidation=0, flash_loan=0, note="", labeler="A", guide_version=rl.GUIDE_VERSION)
    b.update(kw)
    return b


class ReviewLabelsTest(unittest.TestCase):
    def test_guide_is_pinned(self):
        # 라벨 기준 문서를 고치면 GUIDE_VERSION 과 GUIDE_SHA256 을 함께 올린다
        self.assertEqual(rl.guide_sha256(), rl.GUIDE_SHA256)
        self.assertEqual(rl.LABELS, ev.LABELS)
        for label in rl.LABELS:
            self.assertIn(f"`{label}`", rl.GUIDE.read_text(encoding="utf-8"))
        # v2: 검토 화면이 프로그램의 제안을 보여 준다. 블라인드였던 v1 라벨은 받지 않아 섞이지 않는다
        self.assertEqual(rl.GUIDE_VERSION, "label-guide-v2")
        self.assertIn("label-guide-v2", rl.GUIDE.read_text(encoding="utf-8"))
        self.assertIn("라벨 기준 문서가 바뀌었습니다", rl.validate(body(guide_version="label-guide-v1"))[1])

    def test_validate_normalises(self):
        rec, err = rl.validate(body(tx_hash=" " + TX.upper().replace("0X", "0x") + " ", liquidation="1", flash_loan=True,
                                    labeler=" 정 ", note=" 두 풀\n순환 "))
        self.assertIsNone(err)
        self.assertEqual(rec, dict(id="", tx_hash=TX, label="arbitrage", liquidation=1, flash_loan=1, note="두 풀\n순환",
                                   labeler="정", guide_version=rl.GUIDE_VERSION))
        self.assertEqual(rl.validate(body(note="첫 줄\r\n둘째\r셋째"))[0]["note"], "첫 줄\n둘째\n셋째")  # 엑셀 CRLF
        self.assertEqual(rl.validate(body(note="가" * rl.NOTE_MAX))[1], None)
        self.assertIn("자 이하", rl.validate(body(note="가" * (rl.NOTE_MAX + 1)))[1])
        self.assertIn("쓸 수 없는 글자", rl.validate(body(note="a\x01"))[1])

    def test_validate_rejects(self):
        for b in (None, [], body(tx_hash=TX[:-1]), body(label="ARBITRAGE"), body(liquidation=-1), body(flash_loan=1.0),
                  body(label="unclear"), body(note=1), body(labeler=None), body(labeler="\t"), body(guide_version=None),
                  body(id="x" * 17), body(note="\ud800"), body(note="a\x01b"), body(labeler="정\t아"), body(labeler="\udc00")):
            rec, err = rl.validate(b)
            self.assertIsNone(rec)
            self.assertIsInstance(err, str)

    def test_csv_round_trip_and_resolve(self):
        recs = [dict(rl.validate(body(label="arbitrage", labeler="A"))[0], reviewed_at="2026-11-14T01:00:00Z", record_id="r1", channel="server"),
                dict(rl.validate(body(label="not_arbitrage", labeler="A"))[0], reviewed_at="2026-11-14T02:00:00Z", record_id="r2", channel="browser"),
                dict(rl.validate(body(label="not_arbitrage", labeler="B"))[0], reviewed_at="2026-11-14T00:30:00Z", record_id="r3", channel="server"),
                dict(rl.validate(body(tx_hash="0x" + "cd" * 32, label="arbitrage", labeler="A"))[0], reviewed_at="2026-11-14T03:00:00Z"),
                dict(rl.validate(body(tx_hash="0x" + "cd" * 32, label="unclear", note="모름", labeler="B"))[0], reviewed_at="2026-11-14T03:00:00Z")]
        text = rl.to_csv(recs)
        self.assertEqual(text.splitlines()[0], ",".join(rl.EXPORT_COLUMNS))   # 끝에 묶음 열(set)
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "h.csv"
            p.write_text("﻿" + text + "," + TX + ",nope,0,0,,A,,,,\n", encoding="utf-8")  # BOM, 잘못된 행 하나
            got, bad = rl.read_csv(p)
            self.assertEqual(len(got), 5)
            self.assertEqual([line for line, _ in bad], [7])
            labels, conflicts = rl.resolve(got)
        # A 의 늦은 기록(not_arbitrage)과 B 가 같다 -> 사람 라벨. 두 번째 거래는 A·B 가 달라 충돌
        self.assertEqual(labels[TX], dict(label="not_arbitrage", liquidation=0, flash_loan=0, labelers=2, records=3))
        self.assertEqual(conflicts, {"0x" + "cd" * 32: {"A": "arbitrage", "B": "unclear"}})

    def test_excel_saved_csv(self):
        # 엑셀이 다시 저장한 CSV: 셀 안 줄바꿈과 줄 끝이 CRLF, 한글판 기본 인코딩 cp949. 수식처럼 보이는 메모는 ' 로 감싼다
        recs = [dict(rl.validate(body(note="=첫 줄\n둘째 줄", labeler="@정"))[0], reviewed_at="2026-11-14T01:00:00Z")]
        text = rl.to_csv(recs)
        self.assertIn(",\"'=첫 줄\n둘째 줄\",", text)  # 따옴표로 감싼 셀에서도 ' 가 앞에 붙는다
        self.assertIn(",'@정,", text)
        with tempfile.TemporaryDirectory() as d:
            for enc in ("utf-8", "cp949"):
                p = pathlib.Path(d) / f"{enc}.csv"
                p.write_bytes(text.replace("\n", "\r\n").encode(enc))
                got, bad = rl.read_csv(p)
                self.assertEqual(bad, [], enc)
                self.assertEqual((got[0]["note"], got[0]["labeler"]), ("=첫 줄\n둘째 줄", "@정"), enc)

    def test_read_csv_needs_columns(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "h.csv"
            p.write_text("id,label\nAS001,arbitrage\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                rl.read_csv(p)

    def test_filled_review_list_is_a_valid_input(self):
        # 검토 목록(review_list.csv) 열에 라벨만 채워도 --human-labels 로 읽힌다 (guide_version 이 없으면 현재 판)
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "list.csv"
            p.write_text("n,id,tx_hash,block,basescan_url,label,liquidation,flash_loan,note,labeler\n"
                         f"R01,AS001,{TX},1,https://basescan.org/tx/{TX},lp_redemption,,,,정\n"
                         f"R02,AS002,0x{'cd' * 32},1,x,,,,,\n", encoding="utf-8")
            got, bad = rl.read_csv(p)
        self.assertEqual([(r["id"], r["label"], r["liquidation"]) for r in got], [("AS001", "lp_redemption", 0)])
        self.assertEqual(len(bad), 1)


def sw(**kw):
    b = dict(set="sandwich", id="SW001", tx_hash=TX, label="sandwich", note="", labeler="A", guide_version=rl.SANDWICH_GUIDE_VERSION)
    b.update(kw)
    return b


class SandwichLabelsTest(unittest.TestCase):
    def test_guide_is_pinned_and_plain(self):
        # 샌드위치 기준 문서를 고치면 SANDWICH_GUIDE_VERSION 과 SANDWICH_GUIDE_SHA256 을 함께 올린다
        text = rl.SANDWICH_GUIDE.read_text(encoding="utf-8")
        self.assertEqual(rl.guide_sha256(rl.SANDWICH_GUIDE), rl.SANDWICH_GUIDE_SHA256)
        self.assertEqual((rl.SANDWICH_GUIDE_VERSION, rl.SANDWICH_LABELS), ("sandwich-guide-v1", ("sandwich", "not_sandwich", "unclear")))
        self.assertIn(rl.SANDWICH_GUIDE_VERSION, text)
        for label in rl.SANDWICH_LABELS:
            self.assertIn(f"`{label}`", text)
        for word in ("정답", "정밀도", "정확도"):
            self.assertNotIn(word, text)
        self.assertIn("손해를 봤어도", text)     # 이익은 기준이 아니다
        self.assertIn("Flashblock", text)

    def test_validate_sandwich(self):
        rec, err = rl.validate(sw(note=" 앞뒤 붙음 ", labeler=" 정 "))
        self.assertIsNone(err)
        self.assertEqual(rec, dict(id="SW001", tx_hash=TX, label="sandwich", liquidation=0, flash_loan=0, note="앞뒤 붙음", labeler="정",
                                   guide_version=rl.SANDWICH_GUIDE_VERSION, set="sandwich"))
        self.assertEqual(rl.validate(sw(label="not_sandwich", liquidation="0", flash_loan=False))[0]["label"], "not_sandwich")
        self.assertEqual(rl.validate(sw(label="unclear", note="조각 모름"))[1], None)
        # 아비트라지 본문은 예전 그대로: set 키가 없다 (set 을 arbitrage 로 줘도 같다)
        plain = rl.validate(body())[0]
        self.assertNotIn("set", plain)
        self.assertEqual(rl.validate(body(set="arbitrage"))[0], plain)

    def test_validate_sandwich_rejects(self):
        for b, why in ((sw(label="arbitrage"), "라벨"), (body(label="sandwich"), "라벨"), (sw(label="liquidation"), "라벨"),
                       (sw(guide_version=rl.GUIDE_VERSION), "기준 문서"), (body(guide_version=rl.SANDWICH_GUIDE_VERSION), "기준 문서"),
                       (sw(id=""), "번호"), (sw(id="RV001"), "번호"), (sw(id="SW1"), "번호"), (sw(liquidation=1), "청산"),
                       (sw(flash_loan="1"), "청산"), (sw(set="liquidation"), "묶음"), (sw(set=1), "묶음"), (sw(label="unclear"), "이유")):
            rec, err = rl.validate(b)
            self.assertIsNone(rec, b)
            self.assertIn(why, err, b)

    def test_csv_set_column_splits_the_sets(self):
        recs = [dict(rl.validate(body(labeler="A"))[0], reviewed_at="2026-12-06T01:00:00Z"),
                dict(rl.validate(sw(labeler="B"))[0], reviewed_at="2026-12-06T02:00:00Z"),
                dict(rl.validate(sw(id="SW002", label="unclear", note="모름", labeler="C"))[0], reviewed_at="2026-12-06T03:00:00Z")]
        text = rl.to_csv(recs)
        self.assertEqual([l.split(",")[-1] for l in text.splitlines()], ["set", "arbitrage", "sandwich", "sandwich"])
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "all.csv"
            p.write_text(text, encoding="utf-8")
            arb, bad = rl.read_csv(p)                       # 기본: 아비트라지만, 샌드위치 행은 버린 행에도 넣지 않는다
            self.assertEqual(([r["labeler"] for r in arb], bad), (["A"], []))
            got, bad = rl.read_csv(p, review_set="sandwich")
            self.assertEqual(([(r["id"], r["label"], r["set"]) for r in got], bad), ([("SW001", "sandwich", "sandwich"), ("SW002", "unclear", "sandwich")], []))


if __name__ == "__main__":
    unittest.main()
