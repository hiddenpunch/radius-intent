"""운영 주체 관계 그래프: 여러 지갑을 쓰는 운영 주체 후보를 확인된 간선과 명시한 규칙으로만 묶는다.

노드는 EOA, 컨트랙트, 토큰, 풀이다. 간선마다 근거 수준을 붙인다.
- confirmed: 온체인 거래·호출 결과로 직접 확인 (거래 해시 또는 원문 파일 SHA-256 포함).
- inferred: 같은 컨트랙트를 함께 씀, 같은 자금원, 시간대 분포가 비슷함 같은 추정. 묶음을 만들 때 쓰지 않는다.

운영 주체 후보 묶음은 confirmed 간선에 아래 규칙(CLUSTER_RULES)을 적용해서만 만든다.
같은 묶음이라도 같은 운영자로 확인했다는 뜻은 아니다 (docs/SPEC.md 용어 절).

원문은 레포 밖 radius-data 에서 읽는다. 기존 검증기 캐시(direct_evidence/cache)는 읽기만 하고,
새 RPC 응답은 <out>/cache 에 바이트 그대로 저장한다(direct_evidence.Source 와 같은 형식).
그래서 --offline 으로 네트워크 없이 같은 결과가 다시 나온다. 결과에는 전체 주소가 들어가므로
레포에는 --public 으로 만든 가린 요약만 넣는다.

사용:
  RADIUS_ENV_FILE=/path/to/.env python3 data-pipeline/operator_graph.py --data ../radius-data
  python3 data-pipeline/operator_graph.py --data ../radius-data --offline --public mockup-data/operator_graph.json
"""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
import time
import urllib.error
import urllib.request
from pathlib import Path

import direct_evidence as de
from pipeline import digest, encoded, now, write_json
from screen_scoring import ENTRYPOINTS

ROOT = Path(__file__).resolve().parent.parent
VERSION = "operator-graph-v1"
DEFAULT_TO_BLOCK = de.DEFAULT_TO_BLOCK
REPEAT_SHARE = 0.8      # 주소 선별의 '한 상대 반복'과 같은 값 (screen_addresses.py)
REPEAT_MIN_SENDS = 20   # 같은 곳 (송신 20건 이상)
TOP_PEERS = 3           # 주소마다 코드를 확인할 호출 상대 수. 요청량 제한, 탐색값
COMMON_FUNDER = 10      # 이 수 이상의 주소에 처음 ETH 를 보낸 자금원은 거래소·브리지 같은 공용 자금원일 수 있다고 표시. 탐색값
PAIR_LIMIT = 30         # 추정 묶음이 이보다 크면 쌍 간선을 만들지 않는다 (묶음만 기록)
HOUR_SIM_HIGH = 0.98    # 시간대 유사도 기준값을 셀 때의 경계 (기업 제공 봇 사례의 최솟값 근처). 탐색값
SAMPLE_TX = 3           # 간선마다 남기는 거래 해시 수
ZERO = de.ZERO
OWNER_SELECTOR = de.OWNER  # owner()

# 공개 컨트랙트 상수 (주소 그대로 적어도 되는 것). 봇 후보·공용 자금원 판단에서 뺀다.
PUBLIC = dict(de.PUBLIC_ROUTERS, **{a: f"ERC-4337 EntryPoint {v}" for a, v in ENTRYPOINTS.items()}, **{
    de.WETH: "WETH", de.USDC: "USDC", de.V4_POOL_MANAGER: "Uniswap V4 PoolManager",
    de.V4_POSITION_MANAGER: "Uniswap V4 PositionManager", de.BALANCER_V3_VAULT: "Balancer V3 Vault",
    "0x000000000022d473030f116ddee9f6b43ac78ba3": "Permit2", "0xca11bde05977b3631167028862be2a173976ca11": "Multicall3",
    ZERO: "0 주소"})

NODE_KINDS = ("eoa", "contract", "token", "pool", "unknown")
EDGE_KINDS = {  # 이름 -> (기본 근거 수준, 설명). ontology.json 과 같아야 한다 (test_operator_graph.py)
    "calls": ("confirmed", "EOA 가 주소로 거래를 보냄 (호출). 횟수 = 서로 다른 거래 해시 수"),
    "transfer": ("confirmed", "주소 간 ETH·토큰 이동 (거래 해시)"),
    "gas_funding": ("confirmed", "이 EOA 가 처음 받은 ETH 를 보낸 주소 (외부 거래 기준)"),
    "owner": ("confirmed", "컨트랙트 owner() 를 고정 블록에서 읽은 값"),
    "hardcoded": ("confirmed", "컨트랙트 바이트코드에 EOA 주소 20바이트가 박혀 있음"),
    "uses_pool": ("confirmed", "검증기가 영수증 로그로 해석한 스왑이 이 풀을 지남"),
    "pool_token": ("confirmed", "풀의 스왑 다리가 이 토큰을 주고받음"),
    "shared_contract": ("inferred", "두 EOA 가 같은 봇 후보 컨트랙트를 송신의 80% 이상 호출"),
    "same_funder": ("inferred", "두 EOA 가 처음 받은 ETH 의 송신자가 같음"),
}
CLUSTER_RULES = {
    "K1_owner": "컨트랙트의 owner() 값이 그 주소 (owner 간선)",
    "K2_hardcoded_caller": "EOA 가 컨트랙트를 호출하고, 그 EOA 주소가 컨트랙트 바이트코드에 박혀 있음 (calls + hardcoded)",
    "K3_funded_by_owner": "EOA 가 컨트랙트를 호출하고, 그 컨트랙트 owner 에게서 ETH 를 직접 받음 (calls + owner + transfer)",
}


def find_data(start=ROOT):
    """상위 폴더를 거슬러 올라가며 radius-data 를 찾는다."""
    for p in (start, *start.parents):
        if (p / "radius-data").is_dir():
            return p / "radius-data"
    return start.parent / "radius-data"


def lines(path):
    return [x.strip().lower() for x in Path(path).read_text().splitlines() if x.strip()] if Path(path).exists() else []


def sha_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def mask(address):
    return de.mask(address)


def code_kind(code):
    """'0x' -> eoa, EIP-7702 위임(0xef0100…) -> eoa, 그 밖은 contract."""
    if code in (None, "", "0x"):
        return "eoa"
    return "eoa" if de.delegation_target(code) else "contract"


# ------------------------------------------------------------------ 원문 접근 (캐시)

def throttled_transport(key, min_interval=0.25, retries=8, sleep=time.sleep, opener=urllib.request.urlopen,
                        clock=time.monotonic):
    """Alchemy Base 메인넷 전송 함수. 초당 4요청(간격 0.25초), 429·5xx 는 min(2^k, 30) 초 기다려 재시도.
    끝까지 429·5xx 면 오류를 내고 캐시에 남기지 않는다(일시적 거절은 원문 근거가 아님). 그 밖의 HTTP 거절
    (무료 플랜에서 막힌 메서드 등)은 direct_evidence.Source.fetch 처럼 오류 본문으로 돌려줘 캐시에 남긴다.
    URL 에 키가 들어가므로 URL·키는 오류 문구와 기록 어디에도 남기지 않는다."""
    url = "https://base-mainnet.g.alchemy.com/v2/" + key
    state = dict(last=-1e9, http=0, retried=0)

    def send(request):
        data = encoded(request).encode()
        for attempt in range(retries):
            wait = min_interval - (clock() - state["last"])
            if wait > 0:
                sleep(wait)
            state["last"] = clock()
            state["http"] += 1
            try:
                req = urllib.request.Request(url, data, {"content-type": "application/json",
                                                         "user-agent": "radius-intent-research/1.0"})
                with opener(req, timeout=60) as response:
                    body = response.read()
                answer = json.loads(body)
                if isinstance(answer, dict) and "error" in answer and answer["error"].get("code") == 429:
                    raise urllib.error.HTTPError("", 429, "rate", None, None)
                return body
            except urllib.error.HTTPError as error:
                if error.code in (429, 500, 502, 503, 504):
                    if attempt == retries - 1:
                        raise RuntimeError(f"{request['method']}: HTTP {error.code} after {retries} attempts") from None
                    state["retried"] += 1
                    sleep(min(2 ** attempt, 30))
                    continue
                text = error.read().decode(errors="replace") if error.fp else ""
                return encoded(dict(jsonrpc="2.0", id=1, error=dict(code=f"http_{error.code}",
                                                                    message=text[:300]))).encode()
            except (urllib.error.URLError, TimeoutError):
                if attempt == retries - 1:
                    raise RuntimeError(f"{request['method']}: network unavailable") from None
                state["retried"] += 1
                sleep(min(2 ** attempt, 30))
    send.state = state
    return send


class ChainSource:
    """기존 캐시(읽기 전용) -> 이 갈래의 캐시 순서로 찾는다. 새 요청은 이 갈래의 캐시에만 쓴다."""

    def __init__(self, shared_dirs, own_dir, transport=None, offline=False):
        self.shared = [de.Source(d, offline=True) for d in shared_dirs if (Path(d) / "responses").is_dir()]
        self.own = de.Source(own_dir, offline=offline or transport is None, transport=transport)
        self.by_method = Counter()
        self.hits = Counter()

    def where(self, method, params):
        for s in self.shared:
            _, body = s.path(method, params)
            if body.exists() and body.with_suffix(".meta.json").exists():
                return s
        return self.own

    def call(self, method, params):
        s = self.where(method, params)
        self.hits["shared" if s is not self.own else "own"] += 1
        before = self.own.requests
        try:
            return s.call(method, params)
        finally:
            if self.own.requests > before:
                self.by_method[method] += 1

    def ref(self, method, params):
        """근거에 붙일 원문 위치: 어느 캐시인지, 응답 파일, 응답 SHA-256."""
        s = self.where(method, params)
        _, body = s.path(method, params)
        meta = body.with_suffix(".meta.json")
        sha = json.loads(meta.read_text())["sha256"] if meta.exists() else None
        return dict(cache="direct_evidence" if s is not self.own else "operator", method=method,
                    response=str(body.relative_to(s.out)), sha256=sha)

    @property
    def requests(self):
        return self.own.requests


def transfer_params(direction, address, to_block, page_key=None, categories=("external", "erc20")):
    p = {direction: address, "category": list(categories), "withMetadata": True, "excludeZeroValue": False,
         "maxCount": "0x3e8", "order": "desc", "toBlock": hex(to_block)}
    if page_key:
        p["pageKey"] = page_key
    return p


def collect_history(src, address, to_block, more_pages=5):
    """screen_addresses.fetch 와 같은 방식(송신·수신 첫 페이지, 짧게 끝난 쪽만 최대 5페이지 더)으로
    전송 이력을 받는다. 잔고 보충은 하지 않는다. 응답은 캐시에 남아 오프라인에서 같은 이력이 나온다."""
    d, keys, pages, refs = dict(address=address, out=[], **{"in": []}), {}, {"out": 1, "in": 1}, []
    for k, direction in (("out", "fromAddress"), ("in", "toAddress")):
        params = transfer_params(direction, address, to_block)
        answer = src.call("alchemy_getAssetTransfers", [params])
        refs.append(src.ref("alchemy_getAssetTransfers", [params]))
        d[k], keys[k] = answer["transfers"], answer.get("pageKey")
    if d["out"] and d["in"]:
        oldest = lambda ts: min(t["metadata"]["blockTimestamp"] for t in ts)
        s = "out" if oldest(d["out"]) > oldest(d["in"]) else "in"
        o = "in" if s == "out" else "out"
        while keys[s] and pages[s] <= more_pages and oldest(d[s]) > oldest(d[o]):
            params = transfer_params("fromAddress" if s == "out" else "toAddress", address, to_block, keys[s])
            answer = src.call("alchemy_getAssetTransfers", [params])
            refs.append(src.ref("alchemy_getAssetTransfers", [params]))
            d[s] += answer["transfers"]
            keys[s] = answer.get("pageKey")
            pages[s] += 1
    d.update(truncated={k: bool(keys[k]) for k in keys}, pages=pages, to_block=hex(to_block), responses=refs)
    return d


def first_funding(src, address, to_block):
    """처음 받은 ETH(값 > 0 인 외부 거래 1건). 내부 거래로 받은 ETH 는 Alchemy Base 에서 보이지 않는다."""
    params = {"toAddress": address, "category": ["external"], "withMetadata": True, "excludeZeroValue": True,
              "maxCount": "0x1", "order": "asc", "fromBlock": "0x0", "toBlock": hex(to_block)}
    answer = src.call("alchemy_getAssetTransfers", [params])
    rows = answer.get("transfers") or []
    if not rows:
        return None
    t = rows[0]
    return dict(funder=(t.get("from") or "").lower(), tx_hash=t["hash"], block=int(t["blockNum"], 16),
                timestamp=t["metadata"]["blockTimestamp"],
                value_wei=str(int((t.get("rawContract") or {}).get("value") or "0x0", 16)),
                source=src.ref("alchemy_getAssetTransfers", [params]))


def direct_eth(src, sender, recipient, to_block):
    """sender -> recipient 로 직접 보낸 ETH 외부 거래 중 가장 이른 1건."""
    params = {"fromAddress": sender, "toAddress": recipient, "category": ["external"], "withMetadata": True,
              "excludeZeroValue": True, "maxCount": "0x1", "order": "asc", "fromBlock": "0x0", "toBlock": hex(to_block)}
    rows = src.call("alchemy_getAssetTransfers", [params]).get("transfers") or []
    if not rows:
        return None
    t = rows[0]
    return dict(tx_hash=t["hash"], block=int(t["blockNum"], 16), timestamp=t["metadata"]["blockTimestamp"],
                value_wei=str(int((t.get("rawContract") or {}).get("value") or "0x0", 16)),
                source=src.ref("alchemy_getAssetTransfers", [params]))


def read_owner(src, contract, to_block):
    """owner() 를 고정 블록에서 읽는다. 되돌려지거나 32바이트가 아니면 None 과 이유."""
    params = [{"to": contract, "data": OWNER_SELECTOR}, hex(to_block)]
    ref = None
    try:
        value = src.call("eth_call", params)
        ref = src.ref("eth_call", params)
    except de.RPCError as error:
        return None, f"reverted_or_error:{str(error.error.get('code'))}", src.ref("eth_call", params)
    body = (value or "0x")[2:]
    if len(body) != 64 or int(body[:24], 16) != 0:
        return None, "not_an_address", ref
    if int(body, 16) == 0:
        return None, "zero_owner", ref
    return "0x" + body[24:], "ok", ref


# ------------------------------------------------------------------ 이력 요약 (네트워크 없음)

def transfers(raw):
    """원문 전송을 정규화. 자기 자신에게 보낸 전송은 out/in 양쪽에 있어 uniqueId 로 하나만 남긴다."""
    seen, rows = set(), []
    for side in ("out", "in"):
        for t in raw.get(side, []):
            uid = t.get("uniqueId") or (t["hash"], side)
            if uid in seen:
                continue
            seen.add(uid)
            rc = t.get("rawContract") or {}
            cat = t.get("category")
            rows.append(dict(hash=t["hash"], block=int(t["blockNum"], 16), ts=t["metadata"]["blockTimestamp"],
                             sender=(t.get("from") or "").lower(), to=(t.get("to") or "").lower(), category=cat,
                             asset="eth" if cat == "external" else (rc.get("address") or "").lower(),
                             value=int(rc.get("value") or "0x0", 16) if rc.get("value") else 0))
    rows.sort(key=lambda r: (r["block"], r["hash"]))
    return rows


def address_view(address, raw, source=None):
    """주소 하나의 호출·자금 이동 요약. 호출 = 이 주소가 보낸 외부 거래(서로 다른 해시)의 받는 쪽."""
    a = address.lower()
    sent, call_tx = {}, defaultdict(list)
    funds = {}
    hours = [0] * 24
    tokens = set()
    rows = transfers(raw)
    for r in rows:
        if r["category"] == "erc20" and r["asset"]:
            tokens.add(r["asset"])
        if r["category"] == "external" and r["sender"] == a and r["hash"] not in sent:
            sent[r["hash"]] = r["to"]
            hours[int(r["ts"][11:13])] += 1
            if len(call_tx[r["to"]]) < SAMPLE_TX:
                call_tx[r["to"]].append(r["hash"])
        if r["value"] > 0 and r["category"] in ("external", "erc20") and a in (r["sender"], r["to"]) and r["sender"] != r["to"]:
            f = funds.setdefault((r["sender"], r["to"], r["asset"]), dict(n=0, raw_total=0, tx=[]))
            f["n"] += 1
            f["raw_total"] += r["value"]
            if len(f["tx"]) < SAMPLE_TX:
                f["tx"].append(r["hash"])
    calls = Counter(v for v in sent.values() if v and v != a)
    counted = sum(n for p, n in calls.items() if p != ZERO)
    top = [(p, n) for p, n in calls.most_common() if p != ZERO and p not in ENTRYPOINTS]
    return dict(address=a, sends=len(sent), counted_sends=counted, calls=dict(calls), call_tx=dict(call_tx),
                top_peer=top[0][0] if top else None, top_share=round(top[0][1] / counted, 4) if top and counted else 0.0,
                funds=funds, hours=hours, tokens=sorted(tokens), rows=len(rows),
                window=[rows[0]["ts"], rows[-1]["ts"]] if rows else None, truncated=raw.get("truncated"),
                source=source)


def repeat_contracts(view, share=REPEAT_SHARE, min_sends=REPEAT_MIN_SENDS):
    """송신 min_sends 건 이상이고 한 상대가 share 이상인 그 상대 (0 주소·EntryPoint 제외, top_peer 와 같은 셈)."""
    if view["counted_sends"] < min_sends or not view["top_peer"] or view["top_share"] < share:
        return []
    return [view["top_peer"]]


# ------------------------------------------------------------------ 그래프

class Graph:
    def __init__(self):
        self.nodes, self.edges = {}, []

    def node(self, address, kind=None, **attrs):
        n = self.nodes.setdefault(address, dict(id=address, kind="unknown", groups=[]))
        if kind and (n["kind"] == "unknown" or kind in ("token", "pool")):
            n["kind"] = kind
        for k, v in attrs.items():
            if k == "group":
                if v not in n["groups"]:
                    n["groups"].append(v)
            elif v is not None:
                n[k] = v
        return n

    def edge(self, kind, src, dst, level=None, **attrs):
        e = dict(id=f"e{len(self.edges) + 1}", kind=kind, src=src, dst=dst, level=level or EDGE_KINDS[kind][0], **attrs)
        self.edges.append(e)
        return e


class UnionFind:
    def __init__(self):
        self.parent = {}

    def find(self, x):
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def cluster_links(edges):
    """CLUSTER_RULES 를 confirmed 간선에만 적용해 (규칙, a, b, 쓴 간선 id) 목록을 만든다. inferred 는 보지 않는다."""
    confirmed = [e for e in edges if e["level"] == "confirmed"]
    calls = {(e["src"], e["dst"]): e for e in confirmed if e["kind"] == "calls"}
    owner = {e["dst"]: e for e in confirmed if e["kind"] == "owner"}          # contract -> owner 간선 (src=owner)
    hard = {(e["dst"], e["src"]): e for e in confirmed if e["kind"] == "hardcoded"}  # (eoa, contract)
    eth = {}
    for e in confirmed:
        if e["kind"] in ("transfer", "gas_funding") and e.get("asset", "eth") == "eth":
            eth.setdefault((e["src"], e["dst"]), e)
    links = []
    for contract, e in sorted(owner.items()):
        links.append(("K1_owner", e["src"], contract, [e["id"]]))
    for (eoa, contract), c in sorted(calls.items()):
        if (eoa, contract) in hard:
            links.append(("K2_hardcoded_caller", eoa, contract, [c["id"], hard[(eoa, contract)]["id"]]))
        o = owner.get(contract)
        if o and o["src"] != eoa and (o["src"], eoa) in eth:
            links.append(("K3_funded_by_owner", eoa, contract, [c["id"], o["id"], eth[(o["src"], eoa)]["id"]]))
    return links


def clusters(edges, members_of_interest):
    """운영 주체 후보 묶음: cluster_links 로 이은 연결 요소 중 관심 주소(분석한 EOA)가 하나 이상이고 2개 이상인 것."""
    uf, used = UnionFind(), defaultdict(list)
    links = cluster_links(edges)
    for rule, a, b, ids in links:
        uf.union(a, b)
    for rule, a, b, ids in links:
        used[uf.find(a)].append(dict(rule=rule, a=a, b=b, edges=ids))
    groups = defaultdict(set)
    for rule, a, b, ids in links:
        groups[uf.find(a)].update((a, b))
    out = [dict(members=sorted(m), links=used[root]) for root, m in groups.items()
           if len(m) >= 2 and m & members_of_interest]
    out.sort(key=lambda c: (-len(c["members"]), c["members"][0]))
    for i, c in enumerate(out, 1):
        c["id"] = f"OP-{i:03d}"
        c["rules"] = sorted({x["rule"] for x in c["links"]})
    return out


def hour_similarity(a, b):
    """24시간 송신 분포의 코사인 유사도 (UTC). 송신이 없으면 None."""
    na, nb = sum(x * x for x in a) ** 0.5, sum(x * x for x in b) ** 0.5
    return None if not na or not nb else round(sum(x * y for x, y in zip(a, b)) / (na * nb), 4)


def hour_baseline(views, addresses, groups_by_addr=None, threshold=HOUR_SIM_HIGH):
    """시간대 유사도의 기준값: 무작위 300개 주소 쌍 중 유사도가 threshold 이상인 비율 (전체, 그리고 같은 주소 검사
    단계끼리). 24시간 도는 봇끼리는 원래 유사도가 높으므로 추정 묶음의 유사도를 이 값과 함께 읽는다."""
    addrs = sorted(a for a in addresses if a in views and any(views[a]["hours"]))
    cnt = defaultdict(lambda: [0, 0])
    for i, x in enumerate(addrs):
        for y in addrs[i + 1:]:
            s = hour_similarity(views[x]["hours"], views[y]["hours"])
            keys = ["all"]
            if groups_by_addr and groups_by_addr.get(x) and groups_by_addr.get(x) == groups_by_addr.get(y):
                keys.append(groups_by_addr[x])
            for k in keys:
                cnt[k][0] += 1
                cnt[k][1] += s >= threshold
    return dict(threshold=threshold, addresses=len(addrs),
                pairs={k: dict(pairs=n, high=h, share=round(h / n, 4) if n else None) for k, (n, h) in sorted(cnt.items())})


def inferred_groups(views, funding, bot_contracts, funder_kind):
    """추정 관계: 같은 봇 후보 컨트랙트를 주로 호출 / 같은 첫 자금원. 묶음과 (작으면) 쌍 간선."""
    groups = []
    by_contract = defaultdict(list)
    for a, v in views.items():
        for c in repeat_contracts(v):
            if c in bot_contracts:
                by_contract[c].append(a)
    for c, members in sorted(by_contract.items()):
        if len(members) >= 2:
            sims = [hour_similarity(views[x]["hours"], views[y]["hours"])
                    for i, x in enumerate(sorted(members)) for y in sorted(members)[i + 1:]]
            sims = sorted(s for s in sims if s is not None)
            groups.append(dict(kind="shared_contract", via=c, members=sorted(members),
                               hour_similarity=dict(min=sims[0], median=sims[len(sims) // 2], max=sims[-1]) if sims else None,
                               calls={m: views[m]["calls"].get(c, 0) for m in sorted(members)}))
    by_funder = defaultdict(list)
    for a, f in funding.items():
        if f and f["funder"]:
            by_funder[f["funder"]].append(a)
    for funder, members in sorted(by_funder.items()):
        if len(members) >= 2:
            groups.append(dict(kind="same_funder", via=funder, members=sorted(members),
                               funder_kind=funder_kind.get(funder, "unknown"), funder_public=PUBLIC.get(funder),
                               common_funder=len(members) >= COMMON_FUNDER))
    return groups


def build(views, sets, codes, owners, funding, owner_eth, episodes_by_set, bot_contracts, token_set):
    """요약된 입력으로 그래프·묶음·추정 관계를 만든다 (네트워크 없음, 테스트 가능)."""
    g = Graph()
    group_of = {}
    for name, addrs in sets.items():
        for a in addrs:
            group_of.setdefault(a, name)
            g.node(a, "eoa", group=name)
    for c, info in codes.items():
        kind = code_kind(info["code"])
        g.node(c, kind, code_bytes=(len(info["code"]) - 2) // 2 if kind == "contract" else None,
               eip7702=bool(de.delegation_target(info["code"])) or None, public_name=PUBLIC.get(c))
    for t in token_set:
        g.node(t, "token", public_name=PUBLIC.get(t))
    # 호출 (이력 원문). 두 분석 주소 사이의 이동은 양쪽 이력에 다 있으므로 먼저 본 쪽 하나만 남긴다
    seen_funds = set()
    for a, v in sorted(views.items()):
        for peer, n in sorted(v["calls"].items(), key=lambda x: (-x[1], x[0])):
            if peer not in codes or code_kind(codes[peer]["code"]) != "contract":
                continue  # 코드를 확인한 상대만 '호출' 간선 (나머지는 자금 이동으로만 남는다)
            g.edge("calls", a, peer, count=n, share=round(n / v["counted_sends"], 4) if v["counted_sends"] else None,
                   share_all=round(n / v["sends"], 4) if v["sends"] else None,  # 전체 송신 중 비중 (share 는 0 주소 송신 제외)
                   tx=v["call_tx"].get(peer, []), source=v["source"])
        for (s, d, asset), f in sorted(v["funds"].items()):
            if (s != a and d != a) or (s, d, asset) in seen_funds:
                continue
            seen_funds.add((s, d, asset))
            for x in (s, d):
                if x not in g.nodes:
                    g.node(x)
            g.edge("transfer", s, d, asset=asset, count=f["n"], raw_total=str(f["raw_total"]), tx=f["tx"], source=v["source"])
    # 첫 ETH 자금원
    for a, f in sorted(funding.items()):
        if f and f["funder"]:
            g.node(f["funder"], group="funder")
            g.edge("gas_funding", f["funder"], a, asset="eth", value_wei=f["value_wei"], tx=[f["tx_hash"]],
                   block=f["block"], timestamp=f["timestamp"], source=f["source"])
    # owner() 와 바이트코드 속 주소
    for c, o in sorted(owners.items()):
        if o["owner"]:
            g.node(o["owner"], group="owner")
            g.edge("owner", o["owner"], c, block=o["block"], source=o["source"])
    for c in sorted(bot_contracts):
        code = codes[c]["code"]
        for a, v in sorted(views.items()):
            if c in v["calls"] and de.code_contains(code, a):
                g.edge("hardcoded", c, a, source=codes[c]["source"])
    for (owner, eoa), t in sorted(owner_eth.items()):
        f = funding.get(eoa)
        if t and not (f and f["tx_hash"] == t["tx_hash"]):  # 첫 자금 거래와 같으면 gas_funding 간선으로 충분
            g.edge("transfer", owner, eoa, asset="eth", count=1, raw_total=t["value_wei"], tx=[t["tx_hash"]],
                   block=t["block"], source=t["source"], rule_query="owner_to_caller")
    # 검증기 결과: 풀과 토큰
    pool_use, pool_tok = defaultdict(lambda: dict(n=0, receipts=[])), defaultdict(int)
    for e in unique_episodes(episodes_by_set.values()):
        actor = e["contract"] if e.get("contract") and e["contract"] in codes and \
            code_kind(codes[e["contract"]]["code"]) == "contract" else e["eoa"]
        for s in (e.get("swaps") or []) + (e.get("vault_swaps") or []):
            m = s.get("market")
            if not m:
                continue
            g.node(m, "pool", protocol=s.get("kind"))
            u = pool_use[(actor, m)]
            u["n"] += 1
            if len(u["receipts"]) < SAMPLE_TX:
                u["receipts"].append(dict(tx=e["tx_hash"], **e["receipt"]))
            for t in (s.get("token_in"), s.get("token_out")):
                if t:
                    g.node(t, "token", public_name=PUBLIC.get(t))
                    pool_tok[(m, t)] += 1
    for (actor, m), u in sorted(pool_use.items()):
        g.node(actor)
        g.edge("uses_pool", actor, m, count=u["n"], receipts=u["receipts"])
    for (m, t), n in sorted(pool_tok.items()):
        g.edge("pool_token", m, t, count=n)
    # 추정 관계
    funder_kind = {a: g.nodes[a]["kind"] for a in g.nodes}
    groups = inferred_groups(views, funding, bot_contracts, funder_kind)
    for grp in groups:
        if len(grp["members"]) > PAIR_LIMIT:
            grp["pairs_omitted"] = True
            continue
        for i, x in enumerate(grp["members"]):
            for y in grp["members"][i + 1:]:
                g.edge(grp["kind"], x, y, via=grp["via"],
                       hour_similarity=hour_similarity(views[x]["hours"], views[y]["hours"]) if x in views and y in views else None)
    interest = set(views)
    cl = clusters(g.edges, interest)
    return g, cl, groups


# ------------------------------------------------------------------ 입력 모으기

def load_sets(data):
    de_dir = data / "direct_evidence"
    return {"random300": lines(data / "random300" / "addresses.txt"),
            "known_arb5": lines(data / "known_arb5" / "addresses.txt"),
            "controls_automation": lines(de_dir / "controls_automation.txt"),
            "controls_human": lines(de_dir / "controls_human.txt")}


def load_results(data):
    de_dir = data / "direct_evidence"
    return {name: json.loads((de_dir / f"{name}_v3" / "results.json").read_text())  # 화면과 같은 검증기 v3 결과
            for name in ("random300", "known_arb5", "controls")}


def unique_episodes(lists):
    """여러 결과의 에피소드를 (eoa, tx_hash) 로 한 번씩만. 대조군과 v6_gain_signal 주소는 random300_v3 와
    controls_v3 에 같은 거래가 두 번 들어 있다 (상태·스왑은 같고 target_group 만 다르다). 먼저 나온 쪽을 쓴다."""
    seen = set()
    for eps in lists:
        for e in eps:
            k = (e["eoa"].lower(), e["tx_hash"])
            if k not in seen:
                seen.add(k)
                yield e


def other_callers(results, sets):
    """기업 제공 봇의 컨트랙트 틀 표본에서 함께 보인 다른 송신 EOA (기업 자료로만 알게 된 주소 = 비공개)."""
    known = set(sets["known_arb5"])
    out = set()
    for f in results["known_arb5"]["frames"]:
        if f["frame"] == "contract":
            out.update(a.lower() for a in f.get("callers", {}))
    return sorted(out - known - set(sets["random300"]))


def histories(data, sets, extra, src, to_block, progress=print):
    """주소 -> (원문 dict, 출처). random300 은 화면이 쓰는 review-v3 원문, known_arb5 는 수집 원문,
    대조군과 다른 송신 EOA 는 collect_history 로 받은 캐시."""
    out = {}
    for a in sets["random300"]:
        p = data / "random300" / "review-v3" / "raw" / f"{a}.json"
        out[a] = (p, dict(file=str(p.relative_to(data)), sha256=sha_file(p)))
    for a in sets["known_arb5"]:
        p = data / "known_arb5" / "raw" / f"{a}.json"
        out[a] = (p, dict(file=str(p.relative_to(data)), sha256=sha_file(p)))
    for a in sets["controls_automation"] + sets["controls_human"] + list(extra):
        if a in out:
            continue
        raw = collect_history(src, a, to_block)
        out[a] = (raw, dict(responses=raw["responses"]))
        progress(f"history {mask(a)}: out {len(raw['out'])} in {len(raw['in'])} (requests {src.requests})")
    return out


def load_raw(entry):
    raw, source = entry
    return (json.loads(Path(raw).read_text()) if isinstance(raw, Path) else raw), source


def collect(data, src, to_block, progress=print):
    """네트워크(또는 캐시)에서 필요한 값을 모아 build() 입력을 만든다."""
    sets = load_sets(data)
    results = load_results(data)
    extra = other_callers(results, sets)
    sets_all = dict(sets, other_callers=extra)
    hist = histories(data, sets, extra, src, to_block, progress)
    views, token_set = {}, set()
    for a, entry in hist.items():
        raw, source = load_raw(entry)
        views[a] = address_view(a, raw, source)
        token_set.update(views[a]["tokens"])
    progress(f"views: {len(views)} addresses")
    # 코드: 주소마다 상위 호출 상대 + (뒤에서) 자금원·owner
    peers = set()
    for v in views.values():
        ranked = [p for p, _ in sorted(v["calls"].items(), key=lambda x: (-x[1], x[0])) if p != ZERO]
        peers.update(ranked[:TOP_PEERS])
    for res in results.values():
        for e in res["episodes"]:
            if e.get("contract"):
                peers.add(e["contract"].lower())
    codes = {}

    def code_of(a):
        if a not in codes:
            params = [a, hex(to_block)]
            codes[a] = dict(code=src.call("eth_getCode", params), source=src.ref("eth_getCode", params))
        return codes[a]

    for p in sorted(peers - token_set - set(PUBLIC)):
        code_of(p)
    progress(f"codes: {len(codes)} (requests {src.requests})")
    bot = set()
    for v in views.values():
        for c in repeat_contracts(v):
            if c in codes and code_kind(codes[c]["code"]) == "contract" and c not in PUBLIC and c not in token_set:
                bot.add(c)
    owners = {}
    for c in sorted(bot):
        owner, status, ref = read_owner(src, c, to_block)
        owners[c] = dict(owner=owner, status=status, block=to_block, source=ref)
    progress(f"bot candidate contracts: {len(bot)}, owner(): {sum(1 for o in owners.values() if o['owner'])} "
             f"(requests {src.requests})")
    funding = {}
    for a in sorted(views):
        funding[a] = first_funding(src, a, to_block)
    progress(f"first funding: {sum(1 for f in funding.values() if f)} / {len(funding)} (requests {src.requests})")
    for x in sorted({f["funder"] for f in funding.values() if f} | {o["owner"] for o in owners.values() if o["owner"]}):
        if x not in PUBLIC:
            code_of(x)
    owner_eth = {}
    for c, o in sorted(owners.items()):
        if not o["owner"]:
            continue
        for a, v in sorted(views.items()):
            if c in v["calls"] and a != o["owner"]:
                f = funding.get(a)
                if f and f["funder"] == o["owner"]:
                    owner_eth[(o["owner"], a)] = dict(tx_hash=f["tx_hash"], block=f["block"], value_wei=f["value_wei"],
                                                      timestamp=f["timestamp"], source=f["source"])
                else:
                    owner_eth[(o["owner"], a)] = direct_eth(src, o["owner"], a, to_block)
    progress(f"owner -> caller ETH checks: {len(owner_eth)} (requests {src.requests})")
    episodes = {k: v["episodes"] for k, v in results.items()}
    return dict(sets=sets_all, views=views, codes=codes, owners=owners, funding=funding, owner_eth=owner_eth,
                episodes=episodes, bot=bot, tokens=token_set, results=results)


# ------------------------------------------------------------------ 공개 범위

def private_set(inp, graph):
    """레포에 전체 주소로 넣지 않을 주소: 기업 제공 5개, 대조군, 그리고 그들을 통해서만 알게 된 주소
    (그들의 호출 상대 중 공개 상수·토큰이 아닌 것, 다른 송신 EOA, 그 자금원·owner, 검증기 주체·보조 주소)."""
    sets = inp["sets"]
    seeds = set(sets["known_arb5"]) | set(sets["controls_automation"]) | set(sets["controls_human"]) | set(sets["other_callers"])
    p = set(seeds)
    for a in seeds:
        v = inp["views"].get(a)
        if v:
            p.update(x for x in v["calls"] if x not in PUBLIC and x not in inp["tokens"])
            p.update(x for (s, d, _) in v["funds"] for x in (s, d) if x not in PUBLIC and x not in inp["tokens"])
        f = inp["funding"].get(a)
        if f and f["funder"]:
            p.add(f["funder"])
    for name in ("known_arb5", "controls"):
        res = inp["results"][name]
        for fr in res["frames"]:
            p.add(fr["address"].lower())
            p.update(x.lower() for x in fr.get("callers", {}))
        for e in res["episodes"]:
            sub = e.get("subject") or {}
            p.update(x.lower() for x in [e.get("eoa"), e.get("contract"), *(sub.get("helpers") or [])] if x)
    for c, o in inp["owners"].items():
        if c in p and o["owner"]:
            p.add(o["owner"])
    p -= set(PUBLIC) | set(inp["tokens"])
    p = {x for x in p if graph.nodes.get(x, {}).get("kind") not in ("token", "pool")}
    return p


def display(address, private, open_set):
    """화면에 보일 주소: 비공개 집합이면 가리고, 그 밖은 그대로. open_set(무작위 300개에서 기업 제공 5개·
    대조군 8개를 뺀 것)에 있으면 비공개 집합의 상대여도 그대로 둔다. 대조군 8개는 300개에서 고른 주소지만
    공개 범위 규칙에 따라 항상 가린다."""
    if not address:
        return address
    return mask(address) if address in private and address not in open_set else address


GROUP_ORDER = ("known_arb5", "controls_automation", "controls_human", "other_callers", "random300")


def group_of(sets):
    """주소 -> 대표 집단 (대조군은 300개 안에 있어도 대조군으로)."""
    out = {}
    for name in GROUP_ORDER:
        for a in sets.get(name, []):
            out.setdefault(a, name)
    return out


def open_addresses(sets):
    """전체 주소로 보여도 되는 분석 주소 = 무작위 300개 - 기업 제공 5개 - 대조군."""
    return set(sets["random300"]) - set(sets["known_arb5"]) - set(sets["controls_automation"]) - set(sets["controls_human"])


def display_tx(tx_hash, private_edge):
    return de.mask_hash(tx_hash) if private_edge else tx_hash


def leak_check(text, private):
    """공개 파일 문자열에 비공개 주소가 전체로(0x 포함·빼고, 대소문자 무관) 들어 있으면 오류."""
    low = text.lower()
    hits = sorted(a for a in private if a[2:] in low)
    if hits:
        raise ValueError(f"공개 파일에 비공개 주소 {len(hits)}개가 전체로 들어 있습니다 (예: {mask(hits[0])})")


# ------------------------------------------------------------------ 출력

def full_result(inp, graph, cl, groups, meta):
    nodes = sorted(graph.nodes.values(), key=lambda n: n["id"])
    return dict(version=VERSION, meta=meta, sets={k: v for k, v in inp["sets"].items()},
                node_kinds=dict(Counter(n["kind"] for n in nodes)),
                edge_counts={f"{k}:{lv}": n for (k, lv), n in sorted(Counter((e["kind"], e["level"]) for e in graph.edges).items())},
                bot_contracts=sorted(inp["bot"]), owners=inp["owners"],
                funding=inp["funding"], clusters=cl, inferred=groups, nodes=nodes, edges=graph.edges,
                rules=CLUSTER_RULES, edge_kinds={k: dict(level=v[0], text=v[1]) for k, v in EDGE_KINDS.items()})


def public_export(full, private):
    """mockup-data/operator_graph.json: 비공개 주소와 그 거래 해시를 가린 요약. 전체 간선은 싣지 않는다."""
    r300 = open_addresses(full["sets"])
    groups_of = group_of(full["sets"])
    nodes = {n["id"]: n for n in full["nodes"]}
    edges = {e["id"]: e for e in full["edges"]}
    show = lambda a: display(a, private, r300)
    is_private_edge = lambda e: e["src"] in private or e["dst"] in private

    def node_view(a):
        n = nodes.get(a, {})
        return dict(id=show(a), masked=show(a) != a, kind=n.get("kind", "unknown"), group=groups_of.get(a) or
                    (n.get("groups") or [None])[0], code_bytes=n.get("code_bytes"), public_name=n.get("public_name"))

    def edge_view(e):
        p = is_private_edge(e)
        src = e.get("source") or {}
        sha = src.get("sha256") if isinstance(src, dict) else None
        return dict(id=e["id"], kind=e["kind"], level=e["level"], src=show(e["src"]), dst=show(e["dst"]),
                    count=e.get("count"), share=e.get("share"), asset=show(e["asset"]) if e.get("asset", "eth") != "eth" else e.get("asset"),
                    tx=[display_tx(h, p) for h in e.get("tx", [])], source_sha256=sha,
                    hour_similarity=e.get("hour_similarity"))

    hidden = lambda a: bool(a) and show(a) != a

    def mixed(addrs):
        """가린 주소와 전체 주소가 한 묶음에 함께 있으면, 전체 주소의 이력(자금원·송금 목록)에서 앞뒤 글자가 맞는
        주소를 찾아 가린 주소를 되찾을 수 있다. 그런 묶음은 화면 데이터에 싣지 않고 개수만 남긴다."""
        addrs = [a for a in addrs if a]
        return any(hidden(a) for a in addrs) and any(not hidden(a) for a in addrs)

    withheld = dict(clusters=0, inferred=Counter())
    clusters_out = []
    for c in full["clusters"]:
        ids = sorted({i for x in c["links"] for i in x["edges"]}, key=lambda i: int(i[1:]))
        if mixed(list(c["members"]) + [y for x in c["links"] for y in (x["a"], x["b"])]
                 + [y for i in ids for y in (edges[i]["src"], edges[i]["dst"])]):
            withheld["clusters"] += 1
            continue
        clusters_out.append(dict(id=c["id"], rules=c["rules"], members=[node_view(a) for a in c["members"]],
                                 links=[dict(rule=x["rule"], a=show(x["a"]), b=show(x["b"]), edges=x["edges"]) for x in c["links"]],
                                 edges=[edge_view(edges[i]) for i in ids]))
    inferred_out, withheld_groups = [], set()
    for n, grp in enumerate(full["inferred"]):
        if mixed(list(grp["members"]) + [grp["via"]]):
            withheld["inferred"][grp["kind"]] += 1
            withheld_groups.add(n)
            continue
        inferred_out.append(dict(kind=grp["kind"], via=node_view(grp["via"]), size=len(grp["members"]),
                                 members=[node_view(a) for a in grp["members"]], hour_similarity=grp.get("hour_similarity"),
                                 calls={show(k): v for k, v in (grp.get("calls") or {}).items()},
                                 common_funder=grp.get("common_funder"), funder_kind=grp.get("funder_kind"),
                                 pairs_omitted=grp.get("pairs_omitted", False)))
    case = known_case(full, withheld_groups)
    if case and set(case.pop("_callers")) & r300:
        raise ValueError("기업 제공 봇 사례의 컨트랙트를 300개 주소도 호출합니다. 그 주소 이력에서 컨트랙트를 찾을 수 있어 공개 범위 검토가 필요합니다")
    out = dict(version=full["version"], meta=full["meta"], node_kinds=full["node_kinds"], edge_counts=full["edge_counts"],
               rules=full["rules"], edge_kinds=full["edge_kinds"],
               sets={k: len(v) for k, v in full["sets"].items()},
               bot_contracts=len(full["bot_contracts"]),
               owners=dict(Counter(o["status"] for o in full["owners"].values())),
               funding=dict(found=sum(1 for f in full["funding"].values() if f), total=len(full["funding"])),
               clusters=clusters_out, inferred=inferred_out, case=case,
               withheld=dict(clusters=withheld["clusters"], inferred=dict(withheld["inferred"]),
                             rule="가린 주소와 전체 주소가 함께 든 묶음은 공개 범위 때문에 싣지 않음 (개수만)"))
    text = json.dumps(out, ensure_ascii=False)
    leak_check(text, set(private) - r300)  # 300개 주소(대조군 제외)는 비공개 주소의 상대여도 전체 주소로 둘 수 있다
    return out


def known_case(full, withheld_groups=()):
    """기업 제공 봇 중 같은 컨트랙트를 호출한 EOA 묶음 (중간보고서 7.4 관찰). 주소는 모두 가린다.
    시각은 날짜까지만 싣는다 (Base 는 2초 블록이라 초 단위 시각이면 블록이 정해져 가린 주소를 되찾을 수 있다).
    첫 ETH 자금원은 가린 주소 대신 '자금원 1, 2…' 이름만 쓴다 (자금원이 300개 주소에도 ETH 를 보냈다면
    300개의 자금원 목록과 앞뒤 글자를 맞춰 되찾을 수 있다). 자금원이 표의 송신 EOA 이면 그 가린 주소를 쓴다."""
    known = set(full["sets"]["known_arb5"])
    edges = full["edges"]
    calls = [e for e in edges if e["kind"] == "calls" and e["src"] in known]
    by_c = defaultdict(list)
    for e in calls:
        by_c[e["dst"]].append(e)
    if not by_c:
        return None
    contract = max(by_c, key=lambda c: (len(by_c[c]), sum(e["count"] for e in by_c[c])))
    nodes = {n["id"]: n for n in full["nodes"]}
    callers = sorted({e["src"] for e in edges if e["kind"] == "calls" and e["dst"] == contract})
    groups_of = group_of(full["sets"])
    fund = full["funding"]
    owner = (full["owners"].get(contract) or {})
    labels = {}
    for a in callers:
        f = (fund.get(a) or {}).get("funder")
        if f and f not in labels:
            labels[f] = mask(f) if f in callers else f"자금원 {sum(1 for x in labels if x not in callers) + 1}"
    shared = {m for g in full["inferred"] if g["kind"] == "shared_contract" and g["via"] == contract for m in g["members"]}
    rows = []
    for a in callers:
        e = next(e for e in edges if e["kind"] == "calls" and e["src"] == a and e["dst"] == contract)
        f = fund.get(a)
        rows.append(dict(id=mask(a), group=groups_of.get(a), calls=e["count"], share=e.get("share"), share_all=e.get("share_all"),
                         first_funder=labels[f["funder"]] if f and f["funder"] else None,
                         funder_is_owner=bool(f and owner.get("owner") and f["funder"] == owner["owner"]),
                         funded_on=f["timestamp"][:10] if f and f.get("timestamp") else None, in_shared=a in shared))
    cluster = next((c["id"] for c in full["clusters"] if contract in c["members"]), None)
    inferred = [dict(kind=g["kind"], size=len(g["members"]), hour_similarity=g.get("hour_similarity"), withheld=n in withheld_groups)
                for n, g in enumerate(full["inferred"])
                if g["via"] == contract or (g["kind"] == "same_funder" and set(g["members"]) & set(callers))]
    return dict(contract=mask(contract), code_bytes=nodes.get(contract, {}).get("code_bytes"),
                owner_status=owner.get("status"), owner=mask(owner["owner"]) if owner.get("owner") else None,
                owner_is_caller=bool(owner.get("owner") in callers) if owner.get("owner") else False,
                callers=rows, cluster=cluster, inferred=inferred, hour_baseline=full.get("hour_baseline"), _callers=callers)


def code_hashes():
    files = ["operator_graph.py", "direct_evidence.py", "pipeline.py"]
    return {f: sha_file(Path(__file__).resolve().parent / f) for f in files}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", default=None, help="radius-data 폴더 (기본: 상위 폴더에서 찾음)")
    ap.add_argument("--out", default=None, help="결과 폴더 (기본 <data>/operator)")
    ap.add_argument("--to-block", type=lambda x: int(x, 0), default=DEFAULT_TO_BLOCK)
    ap.add_argument("--offline", action="store_true", help="캐시만 읽음 (네트워크·키 없음)")
    ap.add_argument("--public", default=None, help="가린 화면 데이터 경로 (예: mockup-data/operator_graph.json)")
    ap.add_argument("--screen", default=str(ROOT / "mockup-data" / "screen_review.json"),
                    help="시간대 유사도 기준값을 단계별로 나눌 screen_review.json (없으면 전체만)")
    args = ap.parse_args()
    data = Path(args.data) if args.data else find_data()
    out = Path(args.out) if args.out else data / "operator"
    out.mkdir(parents=True, exist_ok=True)
    transport = None if args.offline else throttled_transport(de.env_key("ALCHEMY_API_KEY"))
    src = ChainSource([data / "direct_evidence" / "cache"], out / "cache", transport=transport, offline=args.offline)
    started = time.monotonic()
    inp = collect(data, src, args.to_block)
    graph, cl, groups = build(inp["views"], {k: v for k, v in inp["sets"].items()}, inp["codes"], inp["owners"],
                              inp["funding"], inp["owner_eth"], inp["episodes"], inp["bot"], inp["tokens"])
    private = private_set(inp, graph)
    meta = dict(generated_at=now(), to_block=args.to_block, offline=args.offline, code_sha256=code_hashes(),
                requests=dict(new=src.requests, by_method=dict(src.by_method), cache_lookups=dict(src.hits),
                              http=(transport.state["http"] if transport else 0),
                              retried=(transport.state["retried"] if transport else 0)),
                seconds=round(time.monotonic() - started, 1),
                parameters=dict(repeat_share=REPEAT_SHARE, repeat_min_sends=REPEAT_MIN_SENDS, top_peers=TOP_PEERS,
                                common_funder=COMMON_FUNDER, pair_limit=PAIR_LIMIT, hour_sim_high=HOUR_SIM_HIGH),
                scope="확인 간선(confirmed)과 CLUSTER_RULES 로만 묶음을 만든다. 같은 운영자로 확정하지 않는다. "
                      "내부 거래(trace)를 볼 수 없어 컨트랙트가 보낸 ETH·배포자는 보지 않았다.")
    log_path = out / "requests_log.json"  # 온라인 실행마다 요청 수를 쌓아 두고, 오프라인 재실행 결과에도 싣는다
    runs = json.loads(log_path.read_text()) if log_path.exists() else []
    if not args.offline:
        runs.append(dict(run=len(runs) + 1, at=meta["generated_at"], new=src.requests, by_method=dict(src.by_method),
                         http=transport.state["http"], retried=transport.state["retried"], note="완료"))
        write_json(log_path, runs)
    meta["collection_runs"] = runs
    meta["collection_requests"] = sum(r["new"] for r in runs)
    full = full_result(inp, graph, cl, groups, meta)
    screen_groups = None
    if Path(args.screen).exists():
        screen_groups = {a["address"].lower(): "arbitrage" if a["group"].startswith("arbitrage") else a["group"]
                         for a in json.loads(Path(args.screen).read_text())["addresses"]}  # 아비트라지 두 단계는 합쳐 센다
    full["hour_baseline"] = hour_baseline(inp["views"], inp["sets"]["random300"], screen_groups)
    full["private"] = sorted(private)
    write_json(out / "graph.json", full)
    print(f"nodes {len(graph.nodes)} edges {len(graph.edges)} clusters {len(cl)} inferred {len(groups)} "
          f"private {len(private)} new requests {src.requests} (by method {dict(src.by_method)})")
    if args.public:
        pub = public_export(full, private)
        Path(args.public).write_text(json.dumps(pub, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"wrote {args.public}")


if __name__ == "__main__":
    main()
