"""대표 주소마다 근거별 수치와 근거 거래를 붙인 상세표를 만든다 (담당자 피드백).

걸리지 않은 근거도 수치를 보여 기준에 얼마나 가까웠는지 알 수 있게 한다.
단계·그룹·사유는 screen_addresses.screen() 결과를 그대로 쓰고, 근거 거래는 rule_members.js 로 rules.js 를 돌려 얻는다.
네트워크 호출 없이 캐시(raw/<주소>.json)만 읽는다.

사용:
  python3 data-pipeline/detail_report.py radius-data/random300/selected10.txt [--raw 폴더]
결과: <주소파일 이름>_detail.md (담당자용 전체본, 레포 제외), data-pipeline/reports/random300_selected10_detail.md (주소를 가린 레포용)
"""
import argparse, collections, json, pathlib, re, subprocess, tempfile
from decimal import Decimal

import screen_addresses as sa

HERE = pathlib.Path(__file__).resolve().parent
HELPER = HERE / "rule_members.js"
PREV = HERE / "reports" / "random300_selected10.md"  # 처음 보낸 10건 표 (PR #5, 고빈도 평균 기준)
PUBLIC = HERE / "reports" / "random300_selected10_detail.md"
GROUP = {"pattern": "판정 나옴", "no_signal": "판정 없음"}


def rule_members(rows):
    with tempfile.NamedTemporaryFile("w", suffix=".json") as f:
        json.dump(rows, f)
        f.flush()
        out = subprocess.run(["node", str(HELPER), f.name], capture_output=True, text=True, check=True)
    return json.loads(out.stdout)


def prev_groups(path=PREV):
    """PR #5 표의 구분 열. 주소가 앞 6자·끝 4자로 가려져 있어 그 둘로 찾는다."""
    if not path.exists():
        return {}
    pat = re.compile(r"^\| (판정 나옴|판정 없음) \| `(0x[0-9a-f]{4})…([0-9a-f]{4})`")
    return {(m[2], m[3]): m[1] for m in map(pat.match, path.read_text().splitlines()) if m}


def collect(addr, d):
    """screen() 과 같은 행 처리: 공통 구간 행으로 계산하고, 위장 주소만 전체 행으로 본다."""
    res = sa.screen(addr, d)
    every = sa.to_rows(d)
    if not every:
        return {"res": res}
    start = sa.common_start(d)
    rows = [r for r in every if start is None or r["t"] >= start]
    rm = rule_members(rows)
    if len(rows) < len(every):
        rm["lookalike"] = rule_members(every)["lookalike"]
    return {"res": res, "rows": rows, "rm": rm}


def level_text(res):
    """예: 자동화 의심 (활동 강도 1 + 호출 집중 1 + 거래 패턴 0 = 2, 직접 근거 없음, 태그: 위장 주소 접촉(피해 쪽))"""
    s, au = res["score"], res["score"]["automation"]
    direct = (f"직접 근거: 한 거래 안 같은 토큰 순증가 {res['flags']['same_token_gain_txs']}건" if s["direct"] else "직접 근거 없음")
    tags = f"태그: {', '.join(s['tags'])}" if s["tags"] else "태그 없음"
    return (f"{res['level']} (활동 강도 {au['activity']} + 호출 집중 {au['concentration']} + 거래 패턴 {au['pattern']} = {au['total']}, "
            f"{direct}, {tags})")


def fmt_eth(wei):
    return format(Decimal(wei).scaleb(-18).normalize(), "f")


def fmt_gap(a, b):
    s = (sa.bp.ts(b) - sa.bp.ts(a)).total_seconds()
    return f"{s / 60:.0f}분" if s < 3600 else f"{s / 3600:.1f}시간"


def render(items, prev=None, mask=False):
    prev = prev or {}
    if mask:  # 레포용: 전체 주소·해시를 남기지 않는다
        A = lambda a: f"`{a[:6]}…{a[-4:]}`" if a else "(없음)"
        M = lambda a: f"`{a[:6]}…{a[20:24]}…{a[-4:]}`"  # 위장 주소는 앞·끝이 같아 가운데 4자를 더 보인다
        T = lambda h: f"`{h[:10]}…{h[-4:]}`"
    else:
        A = M = lambda a: f"[`{a}`](https://basescan.org/address/{a})" if a else "(없음)"
        T = lambda h: f"[`{h}`](https://basescan.org/tx/{h})"
    hit = lambda b: "걸림" if b else "안 걸림"
    L = ["# 무작위 활동 EOA 대표 10건 상세 근거", "",
         "담당자 피드백에 따라 대표 주소마다 근거별 수치와 근거 거래를 붙였다. 걸리지 않은 근거도 수치를 적어 기준에 얼마나 가까웠는지 볼 수 있게 했다.", "",
         "- 기준 데이터: 주소당 송신·수신 최근 1,000건(Alchemy Base의 ETH·ERC-20 이동) 중 송신·수신 기간이 겹치는 공통 구간. 위장 주소 접촉만 전체 수신으로 본다.",
         "- 시간대: 24시간 활동의 시간대 칸은 KST다. 하루 건수와 날짜(고빈도 송신, 기간)는 판정과 같게 UTC 날짜로 센다.",
         "- 이번 기준 변경: 고빈도 송신을 기간 평균에서 가장 많이 보낸 날의 건수(100건 이상)로 바꿨다. 처음 보낸 10건 표(PR #5)는 평균 기준이었다. "
         "그래서 그룹이 바뀐 주소는 섹션 머리에 \"처음 보낸 판정 → 현재 기준\"으로 표시했다.",
         "- 근거별 기준은 처음 보낸 표의 \"근거별 기준\"과 같고, 고빈도 송신만 위처럼 바뀌었다.",
         "- \"걸림\"은 그 근거의 조건을 넘었다는 뜻이다. 규칙 판정은 우선순위에 따라 하나만 나오므로 걸린 규칙이 판정에 안 보일 수 있다.",
         "- 단계(담당자 피드백): 걸린 근거를 OR로 묶던 \"판정 나옴\" 대신 근거를 나눠 점수를 매긴다. 기준값은 탐색값이며 확인된 사례로 보정하기 전이다.",
         f"  - 직접 근거(아비트라지): 한 거래 안 같은 토큰 순증가 {sa.DIRECT_GAIN_MIN}건 이상이면 \"{sa.LEVELS[0]}\". 사이클은 평가 불가라 넣지 않았다.",
         f"  - 자동화 보조 점수(묶음마다 0 또는 1): 활동 강도(고빈도 송신·100건 이상인 날 {sa.BUSY_DAYS_MIN}일 이상·24시간 고른 활동 중 하나라도) / "
         f"호출 집중(한 주소 반복 호출, 최다 상대가 ERC-4337 EntryPoint면 0점) / 거래 패턴(왕복 스왑). 직접 근거 없이 {sa.AUTOMATION_MIN}점 이상이면 \"{sa.LEVELS[1]}\", 그 밖은 \"{sa.LEVELS[2]}\".",
         "  - 다른 유형 태그(점수 없음): 거래소 중계 지갑, 주소 위장 공격, 위장 주소 접촉(피해 쪽), ERC-4337 번들러.", ""]
    for i, it in enumerate(items, 1):
        res = it["res"]
        a, g = res["address"], GROUP.get(res["group"], res["group"])
        L += [f"## {i}. {A(a)}", ""]
        p = prev.get((a[:6], a[-4:]))
        L.append(f"- 단계: {level_text(res)}")
        L.append(f"- 그룹: 처음 보낸 판정: {p} → 현재 기준: {g}" if p and p != g else f"- 그룹: {g}")
        L.append(f"- 사유: {'; '.join(res['reasons']) or '없음'}")
        if "rows" not in it:
            L += [f"- {res.get('note', '')}", ""]
            continue
        rows, rm, f, rules = it["rows"], it["rm"], res["flags"], res["rules"]
        by_h = {r["h"]: r for r in rows}
        outs = [r for r in rows if r["out"]]
        span = f"{outs[0]['t'][:10]} ~ {outs[-1]['t'][:10]}" if outs else "송신 없음"
        cut = (f"있음 (공통 구간 밖 {res['cut_rows']}행 제외)" if any(res["truncated"].values()) else "없음")
        L += [f"- 규칙 판정: {rules['verdict']}",
              f"- nonce {res['nonce']} · 송신 {res['outgoing']}건 · 기간 {span}",
              f"- 기록 잘림: {cut}", ""]

        per = collections.Counter(r["t"][:10] for r in outs)
        busy = sorted(((d, n) for d, n in per.items() if n >= sa.BUSY_DAY_OUT), key=lambda x: (-x[1], x[0]))[:5]
        L.append(f"- **고빈도 송신** ({hit(f.get('high_frequency'))}): 하루 최대 {f.get('max_day_out', 0)}건 ({f.get('max_day', '-')}) · "
                 f"100건 이상인 날 {f.get('busy_days', 0)}일 · 기간 평균 {f.get('out_per_day', 0)}건/일")
        if busy:
            L.append(f"  - 상위 {len(busy)}일: {', '.join(f'{d}:{n}' for d, n in busy)}")

        top_n = collections.Counter(r["peer"].lower() for r in outs)[f["top_peer"]] if outs else 0
        L.append(f"- **한 주소 반복 호출** ({hit(f.get('one_contract_repeat'))}): 최다 상대 {A(f.get('top_peer'))} "
                 f"{int(f.get('top_peer_share', 0) * 100)}% ({top_n}/{len(outs)}건)")

        ad = rm["allday"]
        L += [f"- **24시간 고른 활동** ({hit(rules['allday']['hit'])}): 균등도 {ad['even']:.2f} · 기간 {ad['spanD']:.1f}일 · 시간대별 송신 수({ad['tz']})", "",
              "  | 시 | " + " | ".join(str(h) for h in range(24)) + " |",
              "  | " + " | ".join(["---"] * 25) + " |",
              "  | 송신 | " + " | ".join(str(c) for c in ad["hours"]) + " |", ""]

        rl = rm["relay"]
        L.append(f"- **거래소 중계 지갑** ({hit(rules['relay']['hit'])}): 받아서 넘긴 쌍 {rl['n']}개 · 보낸 곳 {rl['peers']}곳")
        L += [f"  - {T(x['h'])} → {T(y['h'])} ({fmt_gap(x['t'], y['t'])})" for x, y in rl["pairs"][:3]]

        rt = rm["roundtrip"]
        buys = [m for m, c in zip(rt["members"], rt["dirs"]) if c == "B"]
        sells = [m for m, c in zip(rt["members"], rt["dirs"]) if c == "S"]
        back = sum(1 for m in sells if "eth_back" in by_h.get(m["h"], {}))
        L.append(f"- **왕복 스왑** ({hit(rules['roundtrip']['hit'])}): 매수 {rt['buys']}건 · 매도 {rt['sells']}건 "
                 f"(잔고 비교로 찾은 매도 {back}건) · 적은 쪽 비율 {rt['balance']:.2f} · 전환율 {rt['switchRate']:.2f}")
        if buys:
            L.append(f"  - 매수 예: {', '.join(T(m['h']) for m in buys[:2])}")
        if sells:
            L.append(f"  - 매도 예: {', '.join(T(m['h']) for m in sells[:2])}")

        fx = rm["fixed"]
        dust = rules["fixed"]["hit"] and int(fx["wei"]) < 10**13  # rules.js 판정과 같게 0.00001 ETH 미만일 때만
        if fx["wei"] is None:
            L.append(f"- **주소 위장 공격** ({hit(dust)}): ETH를 보낸 송신 없음")
        else:
            L.append(f"- **주소 위장 공격** ({hit(dust)}): 가장 많이 반복된 금액 {fmt_eth(fx['wei'])} ETH · "
                     f"{fx['n']}/{fx['of']}건 ({fx['share']:.2f})" + (" · 반복은 넘었지만 0.00001 ETH 이상" if fx["hit"] and not dust else ""))
            L.append(f"  - 예: {', '.join(T(m['h']) for m in fx['members'][:2])}")

        lk = rm["lookalike"]
        L.append(f"- **위장 주소 접촉** ({hit(rules['lookalike']['hit'])}): {lk['n']}건 · 위장 주소 {len(lk['from'])}곳 · 흉내 낸 진짜 상대 {len(lk['mimicked'])}곳")
        for fr in lk["from"][:3]:  # rules.js 의 lookalike 와 같은 기준(앞 4·끝 3자리)으로 진짜 상대와 짝짓는다
            real = next(m for m in lk["mimicked"] if fr[2:6].lower() == m[2:6] and fr[-3:].lower() == m[-3:])
            ex = [m for m in lk["members"] if m["peer"] == fr]
            L.append(f"  - {M(fr)} → {M(real)} ({len(ex)}건, 예: {T(ex[0]['h'])})")

        gains = sa.same_token_gains(outs)
        L.append(f"- **한 거래 안 같은 토큰 순증가** ({hit(gains)}): {len(gains)}건")
        for r in gains[:3]:
            net, _ = sa.token_net(r)
            L.append(f"  - {T(r['h'])}: " + ", ".join(f"{A(c)} {n:+d}" for c, n in net.items()))
        L.append("")
    return "\n".join(L) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("addresses", type=pathlib.Path)
    ap.add_argument("--raw", type=pathlib.Path, default=sa.DEFAULT_OUT / "raw")
    a = ap.parse_args()
    addrs = [x.strip().lower() for x in a.addresses.read_text().split() if x.strip().startswith("0x")]
    items = [collect(x, json.loads((a.raw / f"{x}.json").read_text())) for x in addrs]
    prev = prev_groups()
    full = a.addresses.with_name(a.addresses.stem + "_detail.md")
    full.write_text(render(items, prev))
    public = render(items, prev, mask=True)
    PUBLIC.write_text(public)
    left = re.findall(r"0x[0-9a-fA-F]{40}", public)  # 40자 이상 이어진 16진수(전체 주소·해시)가 없어야 한다
    print(f"{len(items)}개 -> {full}, {PUBLIC} (레포용 전체 주소·해시 {len(left)}개)")


if __name__ == "__main__":
    main()
