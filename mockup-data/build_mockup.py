"""실측 데이터를 목업 HTML에 끼워 넣는다."""
import json, urllib.request, sys

def rpc_nonce(a):
    body = json.dumps({"jsonrpc":"2.0","id":1,"method":"eth_getTransactionCount","params":[a,"latest"]}).encode()
    for u in ("https://base-rpc.publicnode.com","https://mainnet.base.org"):
        try:
            r = urllib.request.urlopen(urllib.request.Request(u, body, {"content-type":"application/json","User-Agent":"curl/8"}), timeout=20)
            return int(json.load(r)["result"], 16)
        except Exception: pass
    return None

known = {r["addr"].lower(): r for r in json.load(open("known_addresses.json")) if r.get("sent",0) >= 3}
users = {r["addr"].lower(): r for r in json.load(open("router_users_features.json"))}
relay = json.load(open("real_relay_features.json"))
feat = {**known, **users, relay["addr"].lower(): relay}
ev = json.load(open("events.json"))
tx = json.load(open("example_tx.json"))

P = [
 dict(id="bot", addr="0xbCF1D8f8e1B11a85C99d780Fc2ED2A42eDa7a047", name="아비트라지 봇",
      verdict="체인 간 아비트라지 봇", tone="neutral", origin="담당자님 예시 주소", window="9/16까지 전체", defaultDay="2026-09-08", focus="09:44",
      explain="바이낸스에서 ETH가 들어오면 1분 안에 매수가 시작된다. POKT를 0.05~0.15 ETH씩 나눠 사고, 몇 분 뒤 브리지로 다른 체인에 내보낸다. {span}일 동안 발신 {sent}건이 24시간 고르게 이어졌고, 그중 {bridge}건이 브리지 반출이다. 입금 → 매수 → 반출로 이어지는 사이클만 {cycles}번 잡힌다. Base 안의 체결가는 시세와 1% 이내로 같아 이익은 브리지 건너편에서 나는 것으로 보인다. 체인 간 가격 차이를 노리는 아비트라지 봇으로 판단된다.",
      extra=[{'text': 'Base 체결가가 시세와 1% 이내로 같아, 이익은 브리지 건너편에서 난다', 'src': '케이스 스터디 실측'},
             {'text': '9/23 KyberSwap에서 POKT 5만 개를 0.0092달러에 팔고 0.0087~0.0089달러에 되사, USDC 변화 없이 POKT 1,661개 증가', 'src': 'Radius 샘플 (9/23~9/30)'},
             {'text': 'POKT 15만·10만 개를 POKT 공식 브리지로 이더리움(chainId 1)에 반출', 'src': 'Radius 샘플 (9/23~9/30)'}]),
 dict(id="human", addr="0xf22cdb20645601f2a88e8cf33cd7aafdfa00f440", name="사람 행동에 가까운 지갑",
      verdict="사람 행동에 가까움", tone="neutral", origin="최근 라우터 호출자 31명 중 하나", window="최근 200건",
      explain="{span}일 동안 {sent}건을 {gap} 간격으로 드문드문 보냈다. 상대가 {peers}곳, 쓴 기능이 {methods}가지로 매번 다른 일을 한다. USDC 송금과 승인, Uniswap·1inch 스왑, Relay 브리지, Zora 같은 서비스를 오간다. 상위 3개 기능이 전체의 {top3}에 그쳐 반복되는 경로가 없다. 자동화된 전략보다 사람이 직접 쓰는 지갑에 가깝다.",
      extra=[{'text': 'Uniswap·1inch·Relay·Zora 등 쓰는 서비스가 계속 바뀐다', 'src': '거래 내역 확인'}]),
 dict(id="roundtrip", addr="0x5ad23b36897e13753d40a7d790d096ea40582c36", name="왕복 스왑 봇",
      verdict="왕복 스왑 봇", tone="neutral", origin="최근 라우터 호출자 31명 중 하나", window="최근 200건",
      explain="{span}일 동안 {sent}건을 약 {gap} 간격으로, 24시간 내내 보냈다. 상대는 라우터 한 곳뿐이고 쓰는 기능은 'ETH로 CHEESE 사기'와 'CHEESE를 ETH로 팔기' 두 가지다. 매수 {buys}회, 매도 {sells}회를 거의 번갈아 한다. 한 번에 넣는 돈이 0.0002~0.001 ETH로 이익을 노리기엔 너무 작다. 거래량이나 활동 기록을 쌓는 목적의 봇으로 보인다.",
      extra=[{'text': '거래 토큰은 CHEESE, 한 번에 0.0002~0.001 ETH로 이익을 노리기엔 너무 작다', 'src': '거래 내역 확인'}]),
 dict(id="relay", addr="0x27f82210689e5edbdb66344daba90dbe82366598", name="거래소 중계 지갑",
      verdict="거래소 중계 지갑", tone="neutral", origin="예시 주소가 직접 돈을 보낸 상대", window="최근 200건",
      explain="{span}일 동안 {sent}건을 하루에 한 번꼴로 가끔 보낸다. 예시 지갑에서 USDC와 ETH를 받아 두었다가, 바이낸스 핫월렛 라벨이 붙은 주소로 ETH를 10번(합계 4.83 ETH), USDC를 15번 내보냈다. 받은 것을 한두 곳으로만 넘기는 모양이라, 아비트라지 봇의 수익을 거래소로 옮기는 중계 지갑으로 보인다.",
      extra=[{'text': '예시 지갑이 직접 서명해 USDC 19회, ETH 9회를 보낸 진짜 상대다', 'src': '예시 지갑 거래 내역'}, {'text': 'ETH 10회, 합계 4.83 ETH를 바이낸스 핫월렛 라벨 주소로 보냈다', 'src': '거래 내역 확인'}]),
 dict(id="poison", addr="0x27F85a583C8088E96dF72111FD23DCC154e00598", name="주소 위장 공격",
      verdict="주소 위장 공격", tone="risk", origin="예시 주소의 거래 내역에 섞여 들어온 주소", window="최근 200건",
      explain="예시 지갑 한 곳에만 {fixedN}번 보냈고, 금액은 매번 정확히 0.0000001 ETH다. 자기 가스비는 다른 주소가 딱 필요한 만큼씩 채워 준다. 이 주소는 예시 지갑의 진짜 거래 상대(0x27f8…6598)와 앞 네 자리·끝 세 자리가 같다. 먼지 금액을 보내 피해자 거래 내역에 섞여 들어가, 나중에 주소를 복사할 때 가짜를 집게 만드는 주소 위장 공격으로 판단된다. 간격·상대 수·경로 반복만 보면 거래소 중계 지갑과 비슷하게 나온다. 둘을 가르는 것은 금액 패턴과 흉내 낸 상대다.",
      extra=[{'text': '진짜 거래 상대인 거래소 중계 지갑 0x27f8…6598과 앞 4자리·끝 3자리가 같다', 'src': '예시 지갑 거래 내역'}, {'text': '가스비를 0x7415…9445가 매번 약 0.00000023 ETH씩 채워 준다', 'src': '거래 내역 확인'}]),
]
for p in P:
    f = feat[p["addr"].lower()]
    p["f"] = {k: f[k] for k in ("sent","span_days","gap_median_s","hour_evenness","peers","methods","top3_method_share")}
    p["nonce"] = rpc_nonce(p["addr"])
    e = ev[p["addr"].lower()]
    p["events"] = [[x["t"], 1 if x["dir"]=="out" else 0, x["m"], x["wei"], x["peer"], x["peer_name"] or "",
                    x["tok"], 1 if x["ok"] else 0, x["h"], 1 if x.get("peer_contract") else 0] for x in e]

# Radius 샘플의 도난 제보 주소 (미검증) · 판정 보류로 표시
import importlib.util, math, statistics, collections, pathlib
spec = importlib.util.spec_from_file_location("bp", pathlib.Path(__file__).resolve().parent.parent / "llm-baseline" / "build_packs.py")
bp = importlib.util.module_from_spec(spec); spec.loader.exec_module(bp)
inv_path = bp.PKG / "base-investigation/sample.json"  # Radius 샘플 (레포에는 없음)
inv = json.load(open(inv_path)) if inv_path.exists() else None
def feat_rows(rows):
    out = [r for r in rows if r["out"]]
    sec = sorted(bp.ts(r["t"]).timestamp() for r in out)
    gaps = [b - a for a, b in zip(sec, sec[1:])]
    hrs = collections.Counter(bp.ts(r["t"]).astimezone(bp.KST).hour for r in out); n = len(out)
    meth = collections.Counter(r["m"] or "(none)" for r in out)
    allsec = [bp.ts(r["t"]).timestamp() for r in rows]
    return {"sent": n, "span_days": (max(allsec) - min(allsec)) / 86400, "gap_median_s": statistics.median(gaps) if gaps else 0,
            "hour_evenness": -sum(c / n * math.log(c / n) for c in hrs.values()) / math.log(24) if n else 0,
            "peers": len({r["peer"].lower() for r in out}), "methods": len(meth),
            "top3_method_share": sum(c for _, c in meth.most_common(3)) / n if n else 0}
EXTRA = {"c1": [{"text": "계정이 EIP-7702로 다른 코드에 위임돼 있다 (proxy_type: eip7702)", "src": "Radius 샘플 · 계정 정보"},
                {"text": "8/12 16:31 USDT 4,956.66, 17:44 남은 ETH를 0xf111…8008로 전송", "src": "Radius 샘플 · 상세 거래"}],
         "c2": [{"text": "8/12 0x14c3…9041에게서 USDT 4,956.66과 ETH 수령", "src": "Radius 샘플 · 상세 거래"},
                {"text": "9/14 크로스체인 라우터(metaRoute)로 0.142 ETH 반출", "src": "Radius 샘플 · 상세 거래"}]}
for pid, addr, name, explain in [] if inv is None else [
    ("c1", "0x14c348ac49ca085d36cf8258bd7d9aeb7b4c9041", "도난 제보 주소 A",
     "EIP-7702로 다른 코드에 권한을 위임한 주소다. AugustusV6로 소액 스왑을 0~2초 간격으로 반복하다가, 8/12 16:30쯤 몇 분 안에 USDT 4,956.66과 남은 ETH를 전부 0xf111…8008로 보냈다. 키 탈취 뒤 자산을 쓸어 간 모양과 맞지만, 제보가 검증되지 않았고 이력도 최근 약 50건만 있어 판정은 보류한다."),
    ("c2", "0xf111122404b8c2fc01dff89c65d3104fbb608008", "도난 제보 주소 B",
     "0x14c3…9041에서 8/12에 USDT 4,956.66과 ETH를 받았고, 9/14에 크로스체인 라우터(metaRoute)로 0.142 ETH를 내보냈다. 여러 주소에서 스팸성 토큰과 소액 ETH도 받는다. 자금이 모였다가 다른 체인으로 빠진 지점이지만 제보가 검증되지 않아 판정은 보류한다."),
]:
    rows = bp.rows_from_sample(inv, addr)
    P.append(dict(id=pid, addr=addr, name=name, verdict="판정 보류", override="조사 중 · 판정 보류", tone="neutral",
                  origin="Radius 샘플 · 도난 제보 (미검증)", window="최근 약 50건", explain=explain, extra=EXTRA[pid],
                  f=feat_rows(rows), nonce=rpc_nonce(addr),
                  events=[[r["t"], 1 if r["out"] else 0, r["m"], r["wei"], r["peer"], r["pn"], r["tok"], 1 if r["ok"] else 0, r["h"], 1 if r["pc"] else 0] for r in rows]))

# LLM 기준선 결과 (llm-baseline/evaluate.py 출력)
llm = {}
ev_path = pathlib.Path(__file__).resolve().parent.parent / "llm-baseline" / "eval_sonnet.json"
if ev_path.exists():
    sys.path.insert(0, str(ev_path.parent)); from run_llm import LABELS
    idmap = {"A1": "bot", "A2": "human", "A3": "roundtrip", "A4": "relay", "A5": "poison", "C1": "c1", "C2": "c2"}
    for r in json.load(open(ev_path)):
        if r["id"] in idmap:
            llm[idmap[r["id"]]] = {"label": LABELS[r["llm"]], "stable": r["stable"], "conf": r["conf"], "summary": r["summary"]}
# 판정 기준 v2 사례 결과 (data-pipeline/apply_criteria.py 출력). 화면은 이 파일 값을 그대로 쓴다.
crit_path = pathlib.Path(__file__).resolve().parent.parent / "data-pipeline" / "criteria_case_results.json"
criteria = json.load(open(crit_path, encoding="utf-8")) if crit_path.exists() else None
# 300개 주소 검사 결과 (export_screen_review.py 출력). 화면은 이 파일 값을 그대로 쓴다.
screen_path = pathlib.Path(__file__).resolve().parent / "screen_review.json"
screen = json.load(open(screen_path, encoding="utf-8")) if screen_path.exists() else None
# 검증 화면 (verify_expected.py 출력)과 거래 추적 대조·연결 거래 표의 원문 로그용 증거 DB 기록. 화면은 기대값을 다시 계산하지 않는다.
verify_path = pathlib.Path(__file__).resolve().parent / "verify_expected.json"
verify = json.load(open(verify_path, encoding="utf-8")) if verify_path.exists() else None
inputs_path = crit_path.parent / "criteria_case_inputs.json"
crit_inputs = ({k: v for k, v in json.load(open(inputs_path, encoding="utf-8")).items() if k in ("transactions", "transfers", "swaps")}
               if inputs_path.exists() else None)
# 직접 근거 검증기 결과 (export_direct_evidence.py 출력)와 정답셋 평가(있을 때만). 화면은 이 값을 그대로 쓴다.
direct_path = pathlib.Path(__file__).resolve().parent / "direct_evidence.json"
direct = json.load(open(direct_path, encoding="utf-8")) if direct_path.exists() else None
eval_path = pathlib.Path(__file__).resolve().parent / "answer_set_eval.json"
answer_eval = json.load(open(eval_path, encoding="utf-8")) if eval_path.exists() else None
liq_path = pathlib.Path(__file__).resolve().parent / "liquidation.json"  # 청산 판정기 결과 (export_liquidation.py 출력)
liquidation = json.load(open(liq_path, encoding="utf-8")) if liq_path.exists() else None
sandwich_path = pathlib.Path(__file__).resolve().parent / "sandwich.json"  # 샌드위치 탐지 (export_sandwich.py 출력)
sandwich = json.load(open(sandwich_path, encoding="utf-8")) if sandwich_path.exists() else None
# 규칙 vs 학습 모델 비교 (data-pipeline/model_compare.py 출력). 화면은 이 값을 그대로 쓴다.
model_path = pathlib.Path(__file__).resolve().parent / "model_compare.json"
model = json.load(open(model_path, encoding="utf-8")) if model_path.exists() else None
calib_path = pathlib.Path(__file__).resolve().parent / "calibration.json"  # 재현 검증·점수 보정 (export_calibration.py 출력)
calib = json.load(open(calib_path, encoding="utf-8")) if calib_path.exists() else None
data = {"measuredAt": "2026-09-27", "tx": tx, "profiles": P, "llm": llm, "criteria": criteria, "screen": screen,
        "verify": verify, "criteriaInputs": crit_inputs, "direct": direct, "answerEval": answer_eval, "liquidation": liquidation,
        "sandwich": sandwich, "model": model, "calib": calib}
def load_template(path):
    """app/ 폴더면 shell.html + styles.css + js/*.js(이름순)를 합치고, 파일이면 그대로 읽는다."""
    p = pathlib.Path(path)
    if p.is_dir():
        js = "".join(f.read_text(encoding="utf-8") for f in sorted((p / "js").glob("*.js")))
        return (p / "shell.html").read_text(encoding="utf-8").replace("/*__CSS__*/", (p / "styles.css").read_text(encoding="utf-8"), 1).replace("/*__JS__*/", js, 1)
    return p.read_text(encoding="utf-8")

tpl_path = sys.argv[2] if len(sys.argv) > 2 else "app"
review_path = pathlib.Path(__file__).resolve().parent / "review_items.json"  # 검토 화면 #/review (review_items.py 출력). 단일 템플릿에는 싣지 않는다
data["review"] = json.load(open(review_path, encoding="utf-8")) if review_path.exists() and pathlib.Path(tpl_path).is_dir() else None
suggest_path = review_path.parent / "review_suggestions.json"  # 검토 화면의 프로그램의 제안 (review_items.py 출력)
data["reviewSuggestions"] = json.load(open(suggest_path, encoding="utf-8")) if data["review"] and suggest_path.exists() else None
sandwich_review_path = review_path.parent / "review_sandwich.json"  # 검토 화면의 샌드위치 묶음 #/review/sandwich (review_sandwich.py 출력)
data["reviewSandwich"] = json.load(open(sandwich_review_path, encoding="utf-8")) if data["review"] and sandwich_review_path.exists() else None
if not pathlib.Path(tpl_path).is_dir():
    data["screen"] = data["verify"] = data["criteriaInputs"] = data["direct"] = data["answerEval"] = data["liquidation"] = data["sandwich"] = data["model"] = data["calib"] = None  # story.html(단일 템플릿)은 주소 검사·검증 화면이 없어 싣지 않는다
# 운영 주체 그래프·행동 패턴 (operator_graph.py, patterns.py 의 --public 출력). 앱 템플릿일 때만 싣고, 화면은 이 값을 그대로 쓴다.
for key, name in (("operatorGraph", "operator_graph.json"), ("patterns", "patterns.json")):
    p = pathlib.Path(__file__).resolve().parent / name
    data[key] = json.load(open(p, encoding="utf-8")) if p.exists() and pathlib.Path(tpl_path).is_dir() else None
# 거래 흐름 그래프 (export_direct_flows.py 출력, 약 10MB). 페이지에 넣지 않고 <출력 폴더>/flows/ 에 주소별(a/<주소>.json)·
# 상태별 쪽(ev/<상태>-<쪽>.json) 파일로 나눈다. 화면은 열 때 불러오고, 페이지에는 개수와 쪽 수만 싣는다.
FLOW_PAGE = 40
FLOW_LISTS = ("arbitrage_validated", "hold", "not_arbitrage")
def flow_tokens(rows, table):
    """줄들이 쓰는 토큰만 뽑은 토큰 표."""
    used = set()
    for r in rows:
        f, c = r["f"] or {}, r["cycle"] or {}
        used |= {s[k] for s in f.get("swaps", []) + c.get("legs", []) for k in ("token_in", "token_out")}
        used |= {x.get("token") for x in f.get("transfers", []) + f.get("sender_net", []) + f.get("offledger", [])}
        used.add(c.get("start_token"))
    return {t: table[t] for t in sorted(used - {None}) if t in table}
def write_flows(src, out_dir):
    fl = json.load(open(src, encoding="utf-8"))
    import shutil
    shutil.rmtree(out_dir, ignore_errors=True)
    (out_dir / "a").mkdir(parents=True); (out_dir / "ev").mkdir()
    dump = lambda p, o: p.write_text(json.dumps(o, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    for addr, x in fl["addresses"].items():
        dump(out_dir / "a" / f"{addr}.json", dict(tokens=flow_tokens(x["rows"], fl["tokens"]), rows=x["rows"], hidden=x["hidden"]))
    lists = {}
    for st in FLOW_LISTS:  # 그릴 것이 있는 줄만, 최근 블록부터
        rows = sorted((dict(r, a=a) for a, x in fl["addresses"].items() for r in x["rows"] if r["verdict"] == st and r["f"]),
                      key=lambda r: (-r["block"], r["tx"]))
        pages = [rows[k:k + FLOW_PAGE] for k in range(0, len(rows), FLOW_PAGE)]
        for k, p in enumerate(pages):
            dump(out_dir / "ev" / f"{st}-{k}.json", dict(tokens=flow_tokens(p, fl["tokens"]), rows=p))
        lists[st] = dict(n=len(rows), pages=len(pages))
    m = fl["meta"]
    return dict(page=FLOW_PAGE, lists=lists, counts=m["counts"], verifier=m["verifier"], source_sha256=m["source_sha256"],
                exported_at=m["exported_at"], tokens_seen=m["tokens_seen"], tokens_known=m["tokens_known"])
flows_path = pathlib.Path(__file__).resolve().parent / "direct_flows.json"
data["flows"] = (write_flows(flows_path, pathlib.Path(sys.argv[1]).resolve().parent / "flows")
                 if flows_path.exists() and pathlib.Path(tpl_path).is_dir() else None)
tpl = load_template(tpl_path)
tpl = tpl.replace("/*__RULES__*/", open("rules.js", encoding="utf-8").read())
out = tpl.replace("__DATA__", json.dumps(data, ensure_ascii=False, separators=(",",":")).replace("</", "<\\/"))
dst = sys.argv[1]
open(dst, "w", encoding="utf-8").write(out)
print("written", dst, len(out)//1024, "KB", " nonces:", [(p["id"], p["nonce"]) for p in P])
