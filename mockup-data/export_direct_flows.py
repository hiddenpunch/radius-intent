"""직접 근거 검증기가 판정한 무작위 300개 주소의 거래마다 흐름 그래프 자료를 뽑는다 (#/evidence·#/screen/<주소>).

사용: python3 export_direct_flows.py [--root <radius-data 경로>] [출력 경로]
기본 출력은 이 폴더의 direct_flows.json. 빌드(build_mockup.py)가 이것을 주소별·상태별 작은 파일(site/flows/)로 나눠
화면을 열 때 불러오게 한다 (페이지 HTML 에는 개수만 싣는다).
- 판정: radius-data/direct_evidence/random300_v3/results.json (direct_evidence.json 과 같은 검증기 결과) 그대로.
  통과면 순환 다리와 돈(review_items.suggestion 과 같은 값), 그 밖은 상태와 사유만.
- 그래프: 영수증 원문만으로 만든다 (review_items.flow, 검토 화면 #/review 와 같은 해석). 기존 원문 캐시
  (answer_set/raw, direct_evidence/cache, review/cache)만 읽고 새로 요청하지 않는다 (캐시에 없으면 멈춘다).
  스왑이 있으면 스왑 그래프에 쓰는 값만, 없으면 토큰 이동 그래프에 쓰는 이동까지 싣는다. 그릴 것이 없으면 f 는 null.
- 토큰 기호·자릿수: 검토 캐시(radius-data/review/cache)의 고정 블록 eth_call, 없으면 300개 주소의 전송 원문
  (export_direct_evidence.token_meta). 캐시에 없는 토큰은 한 번 받아 같은 캐시에 둔다 (review_items.py 와 같은 길, 이 스크립트는
  받지 않는다). 기호만 읽힌 토큰은 기호만, 어디에도 없는 토큰은 싣지 않는다 (화면은 원시 단위로 보인다).
- 공개 범위: 비공개 주소(review_items.private_addresses: 알려진 5개와 그 컨트랙트·대조군, 무작위 300개는 뺀다)가 한 번이라도
  나오는 거래는 해시째 싣지 않고 주소별 개수만 남긴다.
"""
import argparse, hashlib, importlib.util, json, pathlib, sys
from collections import Counter
from datetime import datetime, timezone, timedelta

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "data-pipeline"))
import direct_evidence as de  # noqa: E402
import review_items as ri  # noqa: E402

RUN = "random300_v3"   # export_direct_evidence.RUNS["random300"] 와 같은 결과
STATUSES = ("arbitrage_validated", "liquidation", "lp_redemption", "hold", "not_arbitrage")
FLOW_KEYS = ("status", "sender", "to", "swaps", "undecoded_swaps")


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ede = _load("export_direct_evidence", HERE / "export_direct_evidence.py")


def graph_of(f):
    """review_items.flow 의 자료 -> 화면 그래프(rvGraphHtml·rvMoveGraphHtml)가 쓰는 값만. 그릴 것이 없으면 None."""
    if not (f["swaps"] or f["undecoded_swaps"] or f["transfers"] or f["offledger"]):
        return None
    g = {k: f[k] for k in FLOW_KEYS}
    g["gas"] = dict(total_wei=f["gas"]["total_wei"])
    if f["swaps"]:  # 스왑 그래프는 보낸 쪽 순증감(점선 상자)을, 이동 그래프는 이동·장부 밖 이동을 쓴다
        g["sender_net"] = f["sender_net"]
    else:
        g.update(transfers=f["transfers"], offledger=f["offledger"])
    return g


def row_of(e, f, private=frozenset()):
    """검증기 에피소드 하나 + 그 영수증의 flow -> 화면 한 줄. 통과가 아니면 순환·돈은 None."""
    s = ri.suggestion(e, private)
    return dict(tx=e["tx_hash"].lower(), block=e["block_number"], time=str(e["timestamp"]).replace(".000Z", "Z"),
                verdict=e["status"], reasons=s["reasons"], cycle=s["cycle"], money=s["money"], f=graph_of(f))


def rows_of(episodes, verifier, private=frozenset()):
    """한 주소의 에피소드들 -> (줄 목록(블록·거래 순번 순), 쓰인 토큰, 비공개 주소가 나와 뺀 거래 수).
    영수증은 verifier.src 에서 읽는다 (일괄: 오프라인 캐시, 실시간: 검증기가 방금 쓴 캐시)."""
    rows, tokens, hidden = [], set(), 0
    for e in sorted(episodes, key=lambda e: (e["block_number"], e["tx_index"])):
        receipt = verifier.src.call("eth_getTransactionReceipt", [e["tx_hash"].lower()])
        f, toks, seen = ri.flow(verifier, receipt, private)
        if seen & private or {e.get("eoa"), e.get("contract")} & private:
            hidden += 1
            continue
        r = row_of(e, f, private)
        c = r["cycle"] or dict(start_token=None, legs=[])
        tokens |= toks | {c["start_token"]} | {l[k] for l in c["legs"] for k in ("token_in", "token_out")} | {
            o.get("token") for o in f["offledger"]}   # 그래프에 이름이 나오는 토큰 전부 (장부 밖 이동·순환 다리 포함)
        tokens -= {None}
        rows.append(r)
    return rows, tokens, hidden


def token_table(tokens, src=None, root=None, paths=None):
    """{토큰: {symbol, decimals}}: 캐시의 고정 블록 eth_call(src 가 있을 때), 없으면 전송 원문. 기호만 아는 토큰은 기호만
    (수량은 원시 단위로 보인다), 아무것도 모르는 토큰은 뺀다."""
    out, named = {}, {}
    for t in sorted(tokens):
        if src is None:
            break
        try:
            m = ri.token_meta(src, t)
        except RuntimeError as e:
            if not str(e).startswith("Offline cache miss"):
                raise
            continue
        if m.get("decimals") is not None:
            out[t] = m
        elif m.get("symbol"):
            named[t] = m
    rest = set(tokens) - set(out)
    if rest and (root is not None or paths is not None):
        out.update(ede.token_meta(root, rest, paths=paths))
    out.update({t: m for t, m in named.items() if t not in out})
    return dict(sorted(out.items()))


def find_root(explicit=None):
    return ede.find_root(explicit)


def export(root, exported_at=None):
    rd = root / "direct_evidence"
    raw = (rd / RUN / "results.json").read_bytes()
    res = json.loads(raw)
    public = {l.strip().lower() for l in (root / "random300" / "addresses.txt").read_text().splitlines() if l.strip()}
    private = frozenset(ri.private_addresses(root) - public)
    src = ri.ReviewSource([root / "answer_set" / "raw", rd / "cache"], root / "review" / "cache", offline=True)
    verifier = de.Verifier(src, ri.TO_BLOCK)
    per = {}
    for e in res["episodes"]:
        per.setdefault(e["frame_address"], []).append(e)
    addresses, tokens, counts = {}, set(), {s: Counter() for s in STATUSES}
    for addr in sorted(per):
        rows, toks, hidden = rows_of(per[addr], verifier, private)
        tokens |= toks
        addresses[addr] = dict(rows=rows, hidden=hidden)
        for r in rows:
            counts[r["verdict"]]["graph" if r["f"] else "empty"] += 1
    for e in res["episodes"]:
        counts[e["status"]]["all"] += 1
    for s in STATUSES:
        counts[s]["hidden"] = counts[s]["all"] - counts[s]["graph"] - counts[s]["empty"]
    meta_tokens = token_table(tokens, src, root)
    if src.requests:
        raise RuntimeError(f"새 요청이 생겼다 ({src.requests}건): 캐시만 읽어야 한다")
    return dict(
        meta=dict(source_file=f"radius-data/direct_evidence/{RUN}/results.json", source_sha256=hashlib.sha256(raw).hexdigest(),
                  verifier=res["verifier"], to_block=res["to_block"],
                  exported_at=exported_at or datetime.now(timezone(timedelta(hours=9))).isoformat(timespec="seconds"),
                  generator=dict(file="mockup-data/export_direct_flows.py", sha256=hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest()),
                  counts={s: {k: counts[s][k] for k in ("all", "graph", "empty", "hidden")} for s in STATUSES}, tokens_seen=len(tokens),
                  tokens_known=sum(m.get("decimals") is not None for m in meta_tokens.values()),
                  tokens_symbol_only=sum(m.get("decimals") is None for m in meta_tokens.values())),
        tokens=meta_tokens, addresses=addresses)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--root", help="radius-data 경로 (기본: 상위 폴더에서 찾음)")
    ap.add_argument("out", nargs="?", default=str(HERE / "direct_flows.json"))
    args = ap.parse_args()
    data = export(find_root(args.root))
    pathlib.Path(args.out).write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print("written", args.out, pathlib.Path(args.out).stat().st_size, "bytes", data["meta"]["counts"],
          f"tokens {data['meta']['tokens_known']}/{data['meta']['tokens_seen']}")


if __name__ == "__main__":
    main()
