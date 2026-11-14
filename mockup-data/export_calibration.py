"""재현 대조(repro_check.py)와 자동화 점수 보정(calibration_labels.py → calibrate_screen.py) 결과에서 #/calibration 화면에 쓰는 값만 뽑는다.

사용: python3 export_calibration.py [--root <radius-data 경로>] [출력 경로]
입력: <radius-data>/repro/{repro_check.json, calibration_result.json, calibration_labels.json, calibration_sources.json,
      calibration_population.json}. 기본 출력은 이 폴더의 calibration.json.
주소는 모두 0x1234…abcd 로 가리고 거래 해시는 싣지 않는다 (라벨 주소 중 기업 담당자가 비공개로 준 주소·대조군이 섞여 있다).
숫자는 입력 파일 값을 그대로 옮기고 화면에서 다시 계산하지 않는다.
"""
import argparse, hashlib, json, pathlib
from collections import Counter
from datetime import datetime, timezone, timedelta

HERE = pathlib.Path(__file__).resolve().parent
FILES = ("repro_check.json", "calibration_result.json", "calibration_labels.json", "calibration_sources.json",
         "calibration_population.json")
# 중간보고서 7.6 이 남긴 허점과 그 검사. prefixes: 검사 이름 앞부분, categories: repro_check 의 묶음 전체.
HOLES = [
    dict(id="empty", title="빈 보고서·필수 해시 누락", how="주소·대표 사례가 비었거나, 코드·원문·검토 입력 해시가 빠지면 실패",
         prefixes=("nonempty:", "required_hash:"), tests=("test_empty_report_fails", "test_missing_required_hash_fails")),
    dict(id="range", title="캐시와 수집 범위(manifest) 불일치", how="원문 캐시의 종료 블록이 manifest 와 다르거나, 범위 밖 블록이 섞이면 실패",
         prefixes=("manifest:", "cache_range:"), tests=("test_manifest_mismatch_fails", "test_cache_block_beyond_manifest_fails")),
    dict(id="snapshot", title="서로 다른 시점 데이터 섞임", how="300개 주소의 종료 블록이 다르거나, 직접 근거 문서가 둘 이상이거나, 그 문서 없이 검증하면 실패",
         prefixes=("snapshot:", "direct:"), tests=("test_mixed_to_block_fails", "test_two_direct_documents_fail", "test_direct_document_required")),
    dict(id="final_stage", title="최종 표시 판정 대조", how="화면 데이터의 단계·점수를 주소 선별 결과 + 직접 근거 결과로 따로 다시 계산해 비교",
         categories=("screen",), tests=("test_screen_stage_tamper_fails", "test_screen_count_tamper_fails")),
    dict(id="empty_history", title="이력이 빈 양성은 보류", how="이력이 빈 주소가 판정 보류가 아니면 실패 (직접 근거가 있어도)",
         prefixes=("empty_history_pending",), tests=("test_empty_history_positive_fails", "test_empty_history_stage_is_pending")),
    dict(id="hash_format", title="근거 해시 형식", how="근거 거래 해시가 0x + 16진수 64자가 아니면 실패 (보정 라벨도 같은 검사)",
         prefixes=("hash_format",), tests=("test_bad_review_hash_fails", "test_bad_label_hash_rejected")),
    dict(id="direct", title="직접 근거 화면 숫자 재계산", how="검증기 결과 원본에서 상태별 개수·검증 거래를 다시 세어 비교",
         categories=("direct",), tests=("test_direct_count_tamper_fails",)),
    dict(id="answer_set", title="정답셋 평가 숫자 재계산", how="블라인드 키·예비 라벨·재판정·예측에서 정밀도·재현율·구간을 다시 계산해 비교",
         categories=("answer_set",), tests=("test_answer_set_precision_tamper_fails", "test_answer_set_ci_tamper_fails")),
]
SOURCE_KO = {"known_arb5": "기업 담당자가 알려 준 봇 EOA", "erc4337_bundler": "ERC-4337 번들러 (영수증 확인)",
             "controls_human": "대조군 '사람에 가까움'", "controls_automation": "대조군 '자동화'",
             "manager_selected10": "대표 10건 담당자 판정"}
SOURCE_BASIS = {"known_arb5": "기업 담당자가 주소 단위로 알려 줌. 거래별 확인 아님",
                "erc4337_bundler": "표본 50건 영수증에서 공식 EntryPoint 묶음 실행 비중 80% 이상, UserOperation 계정 2곳 이상. 규칙 판정, 사람 확인 아님",
                "controls_human": "우리 v2 규칙이 '사람 행동에 가까움'으로 고른 주소. 사람 확인 아님",
                "controls_automation": "번들러 3개는 위 번들러 라벨과 같음. 나머지 2개(거래소 중계형)는 우리 규칙이 고른 주소라 라벨로 쓰지 않음",
                "manager_selected10": "selected10.md 표의 '담당자 판정' 칸"}
METRIC_KEYS = ("tp", "fp", "tn", "fn", "abstain", "precision", "recall", "f1", "abstain_rate", "precision_ci", "recall_ci")


def mask(a):
    return a[:6] + "…" + a[-4:] if isinstance(a, str) and a.startswith("0x") and len(a) == 42 else a


def find_root(explicit=None):
    if explicit:
        return pathlib.Path(explicit)
    for base in (HERE.parent, *HERE.parents):  # 워크트리에서도 원래 체크아웃의 radius-data 를 찾는다
        if (base / "radius-data" / "repro" / "repro_check.json").exists():
            return base / "radius-data"
    raise FileNotFoundError("radius-data/repro/repro_check.json 없음")


def hole_rows(checks):
    rows = []
    for h in HOLES:
        mine = [c for c in checks if c["category"] in h.get("categories", ()) or
                (c["category"] in ("report", "screen") and c["check"].startswith(h.get("prefixes", ("\0",))))]
        rows.append(dict(id=h["id"], title=h["title"], how=h["how"], checks=len(mine), passed=sum(c["passed"] for c in mine),
                         negative_tests=list(h["tests"])))
    return rows


def metrics(m):
    return {k: m.get(k) for k in METRIC_KEYS}


def export(root, exported_at=None):
    rd = root / "repro"
    raw = {n: (rd / n).read_bytes() for n in FILES}
    rc, result, labels, sources = (json.loads(raw[n]) for n in FILES[:4])
    pop = {r["address"]: r for r in json.loads(raw["calibration_population.json"])["population"]}
    from_config = lambda r, c: sum(r["scoring"]["components"][k] * c["weights"][k] for k in c["weights"])
    prop = result["proposal"]["config"]
    label_rows = []
    for l in labels:
        r = pop[l["address"]]
        label_rows.append(dict(address=mask(l["address"]), source=l["label_source"], label=l["automation_label"], split=l["split"],
                               stage=r["group"], score=r["scoring"]["score"], components=r["scoring"]["components"],
                               proposal_score=from_config(r, prop), proposal_positive=from_config(r, prop) >= prop["threshold"]))
    counted = Counter((l["label_source"], l["automation_label"]) for l in labels)
    excluded = Counter(e["label_source"] for e in sources["excluded"])
    names = list(dict.fromkeys([*SOURCE_KO]))
    source_rows = [dict(source=s, name=SOURCE_KO[s], basis=SOURCE_BASIS[s], positive=counted.get((s, True), 0),
                        negative=counted.get((s, False), 0), excluded=excluded.get(s, 0)) for s in names]
    source_rows[names.index("manager_selected10")]["found"] = sources["manager_selected10"]["judgments_found"]
    return dict(
        meta=dict(exported_at=exported_at or datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
                  generator=dict(file="mockup-data/export_calibration.py", sha256=hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest()),
                  sources={f"radius-data/repro/{n}": hashlib.sha256(raw[n]).hexdigest() for n in FILES},
                  repro_generated_at=rc["generated_at"], labels_generated_at=sources["generated_at"],
                  network_requests=sources["cache_responses"]),
        repro=dict(total=rc["total"], passed=rc["total_passed"], all_passed=rc["passed"],
                   by_category=rc["by_category"], holes=hole_rows(rc["checks"]), summary=rc["summary"],
                   failures=[dict(category=c["category"], check=c["check"]) for c in rc["checks"] if not c["passed"]],
                   scope=rc["scope"]),
        calibration=dict(
            sources=source_rows, splits=result["label_counts"], ties=result["ties"],
            excluded=[dict(address=mask(e["address"]), source=e["label_source"], reason=e["reason"]) for e in sources["excluded"]],
            current=dict(config=result["current"]["config"], train=metrics(result["current"]["train"]),
                         validation=metrics(result["current"]["validation"])),
            proposal=dict(config=prop, train=metrics(result["proposal"]["train"]), validation=metrics(result["validation"])),
            candidates=len(result["candidates"]), decision=result["decision"], stages=result.get("stages"),
            labels=label_rows, bundler_rule={k: v for k, v in sources["bundler_rule"].items() if k in ("min_sampled", "min_share", "min_senders")},
            known_time_point=sources["time_points"]["note"],
            human_labels=sources["manager_selected10"]["judgments_found"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", help="radius-data 경로 (기본: 상위 폴더에서 찾음)")
    ap.add_argument("out", nargs="?", default=str(HERE / "calibration.json"))
    args = ap.parse_args()
    data = export(find_root(args.root))
    pathlib.Path(args.out).write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print("written", args.out, "checks", data["repro"]["passed"], "/", data["repro"]["total"],
          "labels", len(data["calibration"]["labels"]), "decision apply =", data["calibration"]["decision"]["apply"])


if __name__ == "__main__":
    main()
