"""사람 검토 라벨(검토 루프 G)의 형식: 입력 검증, CSV 열, 거래별 라벨 정하기.

site-server/server.py(POST /api/review, GET /api/review/export), 화면 #/review 의 CSV 내려받기,
evaluate_answer_set.py --human-labels 가 이 모듈 하나의 규칙을 같이 쓴다. 표준 라이브러리만 쓴다.

라벨 값과 뜻은 docs/LABEL_GUIDE.md. 기준 문서가 바뀌면 GUIDE_VERSION 과 GUIDE_SHA256 을 함께 올린다
(test_review_labels.py 가 문서의 SHA-256 을 확인한다).

샌드위치 묶음(#/review/sandwich, 본문 `set: "sandwich"`)은 라벨 값·기준 문서가 따로다: docs/LABEL_GUIDE_SANDWICH.md
(SANDWICH_GUIDE_VERSION·SANDWICH_GUIDE_SHA256). 기록에 `set` 이 붙고 청산·플래시론 표시는 늘 0 이다.
`set` 이 없거나 "arbitrage" 인 본문은 예전과 같은 기록(키 `set` 없음)이 된다.
"""
import csv
import hashlib
import io
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
GUIDE = ROOT / "docs" / "LABEL_GUIDE.md"
GUIDE_VERSION = "label-guide-v2"  # v2: 검토 화면이 프로그램의 제안을 보여 준다 (v1 은 검증기 결과를 숨긴 블라인드 라벨)
GUIDE_SHA256 = "9e9ba4b5f02007888695d1e6589e397b4980b2cdd87c8978f93bf63e1c5ecd47"
LABELS = ("arbitrage", "not_arbitrage", "liquidation", "lp_redemption", "unclear")
# 내보내는 CSV 의 열 순서. 앞 7개는 answer_set/label_sheet.csv 와 이름이 같다.
COLUMNS = ("id", "tx_hash", "label", "liquidation", "flash_loan", "note", "labeler",
           "reviewed_at", "guide_version", "record_id", "channel")
# 샌드위치 묶음: 사람은 모양과 순서만 본다 (공격자 이익은 기준이 아니다)
SANDWICH_GUIDE = ROOT / "docs" / "LABEL_GUIDE_SANDWICH.md"
SANDWICH_GUIDE_VERSION = "sandwich-guide-v1"
SANDWICH_GUIDE_SHA256 = "a0316e07eb3febba9343801710971ddda24d87fe15384c7b71f13a749a2e22da"
SANDWICH_LABELS = ("sandwich", "not_sandwich", "unclear")
SETS = ("arbitrage", "sandwich")  # 묶음. 기록에 set 이 없으면 arbitrage
SANDWICH_ID = re.compile(r"SW\d{3}")
# 서버 내보내기 CSV: COLUMNS 뒤에 묶음 열 (review_items.json 의 columns 는 COLUMNS 그대로)
EXPORT_COLUMNS = COLUMNS + ("set",)
CHANNELS = ("server", "browser")
NOTE_MAX, NAME_MAX = 500, 40
TX = re.compile(r"0x[0-9a-f]{64}")
ITEM_ID = re.compile(r"[A-Za-z0-9_-]{0,16}")
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")  # 줄바꿈(\n)·탭(\t) 말고는 제어 문자를 받지 않는다
FORMULA = "=+-@"  # CSV 셀이 이 글자로 시작하면 엑셀이 수식으로 읽으므로 내보낼 때 ' 를 붙이고 읽을 때 뗀다


def utf8_ok(text):
    """짝 없는 서로게이트(\\ud800 등)처럼 UTF-8 로 쓸 수 없는 글자가 없으면 True."""
    try:
        text.encode("utf-8")
        return True
    except UnicodeEncodeError:
        return False


def guide_sha256(path=GUIDE):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def set_of(record):
    """기록·본문·CSV 행의 묶음. 없거나 빈칸이면 arbitrage, 글자가 아니면 None."""
    v = record.get("set")
    if v is None or v == "":
        return "arbitrage"
    return v.strip() if isinstance(v, str) else None


def flag(value):
    """0/1 표시 열: 0, 1, 불리언, "0", "1" 만 받는다. 아니면 None."""
    if value in (0, 1, "0", "1") and not isinstance(value, float):
        return int(value)
    if isinstance(value, bool):
        return int(value)
    return None


def validate(body):
    """요청 본문 한 건 -> (기록 dict, None) 또는 (None, 사용자에게 보일 오류 문구).

    기록 키: id, tx_hash, label, liquidation, flash_loan, note, labeler, guide_version.
    시각·기록 번호·경로(channel)는 저장하는 쪽이 붙인다."""
    if not isinstance(body, dict):
        return None, "요청 형식이 잘못됐습니다"
    kind = set_of(body)
    if kind not in SETS:
        return None, "묶음은 " + ", ".join(SETS) + " 중 하나여야 합니다"
    sandwich = kind == "sandwich"
    labels = SANDWICH_LABELS if sandwich else LABELS
    tx = body.get("tx_hash")
    if not isinstance(tx, str) or not TX.fullmatch(tx.strip().lower()):
        return None, "거래 해시는 0x로 시작하는 64자리 16진수여야 합니다"
    item = body.get("id", "")
    if not isinstance(item, str) or not ITEM_ID.fullmatch(item) or sandwich and not SANDWICH_ID.fullmatch(item):
        return None, "검토 번호 형식이 잘못됐습니다"
    if body.get("label") not in labels:
        return None, "라벨은 " + ", ".join(labels) + " 중 하나여야 합니다"
    liq, flash = flag(body.get("liquidation", 0)), flag(body.get("flash_loan", 0))
    if liq is None or flash is None or sandwich and (liq or flash):
        return None, "청산·플래시론 표시는 0 또는 1 이어야 합니다" + (" (샌드위치는 0)" if sandwich else "")
    note = body.get("note", "")
    if not isinstance(note, str):
        return None, "메모 형식이 잘못됐습니다"
    note = note.replace("\r\n", "\n").replace("\r", "\n")  # 엑셀이 다시 저장한 CSV 는 셀 안 줄바꿈이 CRLF
    if len(note) > NOTE_MAX:
        return None, f"메모는 {NOTE_MAX}자 이하로 적어 주세요"
    if CONTROL.search(note) or not utf8_ok(note):
        return None, "메모에 쓸 수 없는 글자(제어 문자 등)가 있습니다"
    if body["label"] == "unclear" and not note.strip():
        return None, "판단 불가(unclear)는 이유를 메모에 적어 주세요"
    name = body.get("labeler")
    if (not isinstance(name, str) or not name.strip() or len(name.strip()) > NAME_MAX or CONTROL.search(name)
            or "\n" in name or "\t" in name or not utf8_ok(name)):  # 화면(rvCheck)과 같이 탭·줄바꿈도 받지 않는다
        return None, f"검토자 이름은 1~{NAME_MAX}자로 적어 주세요"
    guide = SANDWICH_GUIDE_VERSION if sandwich else GUIDE_VERSION
    if body.get("guide_version") != guide:
        return None, "라벨 기준 문서가 바뀌었습니다. 화면을 새로 고친 뒤 다시 저장해 주세요"
    rec = dict(id=item, tx_hash=tx.strip().lower(), label=body["label"], liquidation=liq, flash_loan=flash,
               note=note.strip(), labeler=name.strip(), guide_version=guide)
    return (dict(rec, set="sandwich") if sandwich else rec), None


def csv_cell(value):
    """내보내는 셀 값. =, +, -, @ 로 시작하면 앞에 ' 를 붙인다(엑셀 수식 방지, read_csv 가 뗀다)."""
    s = "" if value is None else str(value)
    return "'" + s if s[:1] in tuple(FORMULA) else s


def plain_cell(value):
    """csv_cell 이 붙인 ' 를 뗀다."""
    s = value or ""
    return s[1:] if s[:1] == "'" and s[1:2] in tuple(FORMULA) else s


def to_csv(records):
    """기록 목록 -> CSV 문자열 (EXPORT_COLUMNS 순서, 없는 열은 빈칸, 묶음 열은 set_of)."""
    out = io.StringIO()
    w = csv.DictWriter(out, fieldnames=EXPORT_COLUMNS, extrasaction="ignore", lineterminator="\n")
    w.writeheader()
    for r in records:
        w.writerow({c: csv_cell(set_of(r) if c == "set" else r.get(c, "")) for c in EXPORT_COLUMNS})
    return out.getvalue()


def read_csv(path, review_set="arbitrage"):
    """CSV -> (올바른 기록 목록, 버린 행 [(줄 번호, 이유)]). 엑셀이 붙인 BOM 은 무시하고,
    UTF-8 로 읽히지 않으면 엑셀 한글판 기본 저장 형식(cp949)으로 다시 읽는다.
    묶음 열(set, 비면 arbitrage)이 review_set 과 다른 행은 읽지 않는다 (버린 행에도 넣지 않는다)."""
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            text = f.read()
    except UnicodeDecodeError:
        with open(path, encoding="cp949", newline="") as f:
            text = f.read()
    with io.StringIO(text, newline="") as f:
        reader = csv.DictReader(f)
        missing = [c for c in ("tx_hash", "label", "labeler") if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError("사람 라벨 CSV 에 열이 없습니다: " + ", ".join(missing))
        good, bad = [], []
        for line, row in enumerate(reader, start=2):
            if set_of(row) != review_set:
                continue
            body = dict(row, guide_version=row.get("guide_version") or (
                            SANDWICH_GUIDE_VERSION if review_set == "sandwich" else GUIDE_VERSION),
                        note=plain_cell(row.get("note")), labeler=plain_cell(row.get("labeler")))
            for k in ("liquidation", "flash_loan"):
                body[k] = (row.get(k) or "0").strip()
            rec, err = validate(body)
            if err:
                bad.append((line, err))
                continue
            rec.update(reviewed_at=row.get("reviewed_at") or "", record_id=row.get("record_id") or "",
                       channel=row.get("channel") or "", line=line)
            good.append(rec)
    return good, bad


def resolve(records):
    """거래별 사람 라벨 하나 정하기.

    검토자마다 가장 늦은 기록(reviewed_at, 같으면 파일에서 뒤에 있는 행)을 쓴다. 검토자들의 라벨이 모두 같으면
    그 라벨, 다르면 충돌로 두고 사람 라벨을 쓰지 않는다.
    -> ({tx_hash: {label, liquidation, flash_loan, labelers, records}}, {tx_hash: {검토자: 라벨}})"""
    latest = {}
    for r in sorted(records, key=lambda r: (r["reviewed_at"], r["line"])):
        latest.setdefault(r["tx_hash"], {})[r["labeler"]] = r
    labels, conflicts = {}, {}
    for tx, by in latest.items():
        if len({r["label"] for r in by.values()}) > 1:
            conflicts[tx] = {name: r["label"] for name, r in sorted(by.items())}
            continue
        any_ = next(iter(by.values()))
        labels[tx] = dict(label=any_["label"], liquidation=max(r["liquidation"] for r in by.values()),
                          flash_loan=max(r["flash_loan"] for r in by.values()), labelers=len(by),
                          records=sum(r["tx_hash"] == tx for r in records))
    return labels, conflicts
