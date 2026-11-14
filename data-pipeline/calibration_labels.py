"""자동화 점수 보정용 라벨을 출처별로 모아 calibrate_screen.py 입력을 만든다.

라벨은 사람이 하나하나 확인한 정답이 아니다. 행마다 출처(label_source)와 근거 거래를 적는다.
- known_arb5: 기업 담당자가 "청산과 아비트라지를 함께 하는 봇"이라고 알려 준 EOA 5개 -> 자동화 양성
- erc4337_bundler: 300개 중, 표본 거래 영수증에서 공식 EntryPoint 로 다른 계정들의 UserOperation 을 묶어 낸 주소 -> 자동화 양성
- controls_human: 대조군 '사람에 가까움' 3개 (v2 규칙이 고른 주소, 사람 확인 아님) -> 자동화 음성.
  직접 근거 검증기가 아비트라지 거래를 확인한 주소는 라벨이 충돌하므로 뺀다
- manager_selected10: 대표 10건 표(selected10.md)의 '담당자 판정' 칸. 값이 '검토 대기'뿐이면 라벨 0개
분할: 같은 컨트랙트를 주로 부르는 주소(같은 운영자일 수 있음)는 한 묶음으로 같은 쪽에 둔다.

기업 담당자가 알려 준 주소의 매도 후보 잔고 근거는 기존 원문 캐시(direct_evidence/cache, 읽기 전용)에서 먼저 찾고,
없는 요청만 <out>/cache 에 direct_evidence.Source 형식(바이트 그대로 + SHA-256)으로 저장한다. --offline 이면 네트워크를 쓰지 않는다.

사용: python3 data-pipeline/calibration_labels.py --data <radius-data> [--out <radius-data>/repro] [--offline]
"""
import argparse
import copy
import hashlib
import json
import re
import time
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime, timezone, timedelta
from pathlib import Path

import screen_addresses as sa
from direct_evidence import RPCError, Source, encoded, env_key, topic
from screen_scoring import ENTRYPOINTS

ROOT = Path(__file__).resolve().parent.parent
USER_OP_EVENT = topic('UserOperationEvent(bytes32,address,address,uint256,bool,uint256,uint256)')
REPORT = 'random300/deliverables-v8-direct/review_report.json'
SAMPLE = 'direct_evidence/random300_v2/results.json'  # 주소당 최근 거래 50건 표본 (영수증은 cache 에 있음)
BUNDLER_MIN_TXS, BUNDLER_MIN_SHARE, BUNDLER_MIN_SENDERS = 10, 0.8, 2
MIN_INTERVAL = 0.25  # 초당 4요청 이하 (다른 작업과 같은 키를 나눠 쓴다)
TX = re.compile(r'0x[0-9a-f]{64}')


def addresses(path):
    return [x.strip().lower() for x in Path(path).read_text().split() if x.strip().startswith('0x')]


def bundler_evidence(address, receipts):
    """표본 거래 영수증으로 ERC-4337 번들러 역할을 확인한다.

    묶음 거래 = 이 주소가 보냈고, 받는 쪽이 공식 EntryPoint 이며, 그 EntryPoint 가 UserOperationEvent 를 1개 이상 낸 거래.
    양성 조건: 표본 BUNDLER_MIN_TXS 건 이상, 묶음 거래 비중 BUNDLER_MIN_SHARE 이상, UserOperation 보낸 계정 BUNDLER_MIN_SENDERS 곳 이상
    (자기 계정 하나만 쓰는 지갑은 번들러 서비스로 보지 않는다).
    """
    a = address.lower()
    bundles, senders, sample = [], set(), []
    for rc in receipts:
        if not rc:
            continue
        sample.append(rc['transactionHash'])
        to = (rc.get('to') or '').lower()
        ops = [l for l in rc.get('logs', []) if l['address'].lower() == to and l['topics'] and l['topics'][0] == USER_OP_EVENT]
        if (rc.get('from') or '').lower() == a and to in ENTRYPOINTS and ops:
            bundles.append(rc['transactionHash'])
            senders.update('0x' + l['topics'][2][-40:].lower() for l in ops if len(l['topics']) > 2)
    senders.discard(a)
    share = len(bundles) / len(sample) if sample else 0.0
    ok = len(sample) >= BUNDLER_MIN_TXS and share >= BUNDLER_MIN_SHARE and len(senders) >= BUNDLER_MIN_SENDERS
    return dict(is_bundler=ok, sampled=len(sample), bundle_txs=len(bundles), share=round(share, 4),
                distinct_userop_senders=len(senders), evidence_tx_hashes=bundles[:3])


def manager_judgments(md_text):
    """selected10.md 표의 '담당자 판정' 칸. '검토 대기'·빈칸이 아닌 값만 (주소, 값)으로 돌려준다."""
    found, col = [], None
    for line in md_text.splitlines():
        cells = [c.strip() for c in line.strip().strip('|').split('|')] if line.strip().startswith('|') else None
        if not cells:
            continue
        if '담당자 판정' in cells:
            col = cells.index('담당자 판정'); continue
        if col is None or len(cells) <= col or set(cells[0]) <= set('- '):
            continue
        m = re.search(r'0x[0-9a-fA-F]{40}', line)
        value = cells[col]
        if m and value and value != '검토 대기':
            found.append((m.group(0).lower(), value))
    return found


def manager_label(value):
    """담당자 판정 문구 -> 자동화 라벨. 사람/일반 사용자면 False, 봇/자동화면 True, 그 밖은 None."""
    if re.search(r'사람|일반 사용자', value):
        return False
    if re.search(r'봇|자동화', value):
        return True
    return None


def split_groups(rows):
    """라벨 있는 행에 train/validation 을 붙인다. 같은 group 은 같은 쪽, 계급(양성·음성)마다 주소 수를 고르게.
    순서는 group 이름의 SHA-256 으로 정해 다시 돌려도 같다."""
    for label in (True, False):
        groups = {}
        for r in rows:
            if r['automation_label'] is label:
                groups.setdefault(r['group'], []).append(r)
        size = {'train': 0, 'validation': 0}
        for g in sorted(groups, key=lambda g: (-len(groups[g]), hashlib.sha256(g.encode()).hexdigest())):
            side = 'train' if size['train'] <= size['validation'] else 'validation'
            for r in groups[g]:
                r['split'] = side
            size[side] += len(groups[g])
    return rows


class Cached:
    """기존 원문 캐시(읽기 전용)를 먼저 보고, 없으면 새 캐시(온라인이면 요청해 저장)를 쓴다."""
    def __init__(self, old, new):
        self.old, self.new = old, new

    def call(self, method, params):
        try:
            return self.old.call(method, params)
        except RPCError:
            raise
        except RuntimeError:  # 기존 캐시에 없음
            return self.new.call(method, params)

    def retrieved_at(self, method, params):
        """캐시에 기록된 응답 수신 시각 (다시 돌려도 같은 값)."""
        for src in (self.old, self.new):
            meta = src.path(method, params)[1].with_suffix('.meta.json')
            if meta.exists():
                return json.loads(meta.read_text())['retrieved_at']
        return None


def transport(url):
    """초당 4요청 이하, 429·일시 오류는 지수 백오프(1·2·4·8·16초). 오류 메시지에 URL(키)을 넣지 않는다."""
    state = dict(last=0.0)

    def send(request):
        data = encoded(request).encode()
        for attempt in range(6):
            time.sleep(max(0.0, MIN_INTERVAL - (time.monotonic() - state['last'])))
            state['last'] = time.monotonic()
            try:
                req = urllib.request.Request(url, data, {'content-type': 'application/json', 'user-agent': 'radius-intent-research/1.0'})
                with urllib.request.urlopen(req, timeout=60) as response:
                    body = response.read()
                if json.loads(body).get('error', {}).get('code') == 429:
                    raise urllib.error.HTTPError('', 429, 'rate', None, None)
                return body
            except urllib.error.HTTPError as error:
                if error.code in (429, 500, 502, 503, 504) and attempt < 5:
                    time.sleep(2 ** attempt)
                    continue
                raise RuntimeError(f"{request['method']}: HTTP {error.code}") from None
            except (urllib.error.URLError, TimeoutError):
                if attempt == 5:
                    raise RuntimeError(f"{request['method']}: network unavailable") from None
                time.sleep(2 ** attempt)
    return send


def screen_known(raw_dir, source, save_dir):
    """기업 담당자가 알려 준 주소를 300개와 같은 코드로 선별한다. 매도 후보 잔고 근거만 캐시로 채운다(원문 파일은 고치지 않음)."""
    rows = []
    for path in sorted(Path(raw_dir).glob('0x*.json')):
        raw = json.loads(path.read_text())
        filled = copy.deepcopy(raw)
        before = set(filled.get('eth_back_evidence', {}))
        sa.fill_eth_back(source, filled, 200)
        for h, e in filled.get('eth_back_evidence', {}).items():
            if h not in before and 'fetched_at' in e:  # 실행 시각 대신 캐시의 수신 시각을 적어 재실행 결과를 같게 한다
                b, a = hex(e['block_number'] - 1), hex(e['block_number'])
                e['fetched_at'] = max(filter(None, [source.retrieved_at('eth_getTransactionReceipt', [h]),
                                                    source.retrieved_at('eth_getBalance', [raw['address'], b]),
                                                    source.retrieved_at('eth_getBalance', [raw['address'], a])]), default=None)
        save_dir.mkdir(parents=True, exist_ok=True)
        out = save_dir / path.name
        out.write_text(json.dumps(filled))
        r = sa.screen(raw['address'].lower(), filled)
        r['source_sha256'] = hashlib.sha256(out.read_bytes()).hexdigest()
        r['original_source_sha256'] = hashlib.sha256(path.read_bytes()).hexdigest()
        rows.append((r, raw))
    return rows


def build(data, out, offline=True, key=None):
    data, out = Path(data), Path(out)
    report = json.loads((data / REPORT).read_text())
    population = {r['address']: r for r in report['population']}
    sample = json.loads((data / SAMPLE).read_text())
    old = Source(data / 'direct_evidence' / 'cache', offline=True)
    new = Source(out / 'cache', key if not offline else None, offline,
                 transport=None if offline or key is None else transport('https://base-mainnet.g.alchemy.com/v2/' + key))
    source = Cached(old, new)
    labels, excluded = [], []

    # 1) 기업 담당자가 알려 준 5개
    known = []
    for r, raw in screen_known(data / 'known_arb5' / 'raw', source, out / 'known_arb5_raw'):
        known.append(r)
        sends = [t['hash'] for t in raw['out'] if TX.fullmatch(t['hash'] or '')]
        top = (r.get('flags', {}).get('top_peer') or r['address']).lower()
        labels.append(dict(address=r['address'], automation_label=True, label_source='known_arb5',
                           reviewer='기업 담당자 (비공개 전달, 주소 단위 · 거래별 확인 아님)',
                           rationale='청산과 아비트라지를 함께 하는 봇이라고 알려 준 EOA', group='contract:' + top,
                           evidence_tx_hashes=list(dict.fromkeys(sends))[:3], fetched_at=raw.get('fetched_at'),
                           to_block=raw.get('to_block')))

    # 2) 300개 중 ERC-4337 번들러 (표본 거래 영수증으로 확인)
    per = {}
    for e in sample['episodes']:
        per.setdefault(e['eoa'].lower(), []).append(e['tx_hash'])
    bundlers = {}
    for a in sorted(per):
        info = bundler_evidence(a, [old.call('eth_getTransactionReceipt', [h]) for h in per[a]])
        top = (population.get(a, {}).get('flags', {}).get('top_peer') or '').lower()
        info['top_peer_entrypoint'] = top in ENTRYPOINTS
        if info['is_bundler'] or info['top_peer_entrypoint']:
            bundlers[a] = info
    # 같은 앞자리(꾸민 주소, 예: 0x4337…)를 쓰는 번들러는 같은 운영자일 수 있어 한 묶음으로 둔다 (같은 운영자라는 주장은 아님)
    prefix = Counter(a[:6] for a, i in bundlers.items() if i['is_bundler'])
    for a, info in bundlers.items():
        if info['is_bundler']:
            labels.append(dict(address=a, automation_label=True, label_source='erc4337_bundler',
                               reviewer='규칙: ERC-4337 영수증 확인 (사람 확인 아님)',
                               rationale=f"표본 {info['sampled']}건 중 {info['bundle_txs']}건이 공식 EntryPoint 묶음 실행, "
                                         f"UserOperation 계정 {info['distinct_userop_senders']}곳",
                               group=('bundler-prefix:' + a[:6]) if prefix[a[:6]] > 1 else 'bundler:' + a,
                               evidence_tx_hashes=info['evidence_tx_hashes'],
                               to_block=population.get(a, {}).get('to_block')))
        else:
            excluded.append(dict(address=a, label_source='erc4337_bundler', reason='최다 상대는 EntryPoint 지만 영수증 조건 미충족', detail=info))

    # 3) 대조군: controls_automation 은 번들러인지 확인만, controls_human 은 음성(충돌이면 제외)
    validated = {}  # 주소별 검증 거래 해시 (두 실행이 같은 거래를 볼 수 있어 해시로 센다)
    for name in ('random300_v2', 'controls_v2'):
        doc = json.loads((data / 'direct_evidence' / name / 'results.json').read_text())
        for e in doc['episodes']:
            if e['status'] == 'arbitrage_validated':
                validated.setdefault(e['eoa'].lower(), set()).add(e['tx_hash'].lower())
    controls = {}
    for a in addresses(data / 'direct_evidence' / 'controls_automation.txt'):
        controls[a] = 'bundler' if bundlers.get(a, {}).get('is_bundler') else 'not_bundler'
        if controls[a] == 'not_bundler':
            excluded.append(dict(address=a, label_source='controls_automation',
                                 reason='번들러 아님 (거래소 중계형). 우리 규칙이 고른 주소라 라벨로 쓰지 않음'))
    for a in addresses(data / 'direct_evidence' / 'controls_human.txt'):
        if validated.get(a):
            excluded.append(dict(address=a, label_source='controls_human',
                                 reason=f'라벨 충돌: 직접 근거 검증기가 아비트라지 거래 {len(validated[a])}건을 확인'))
            continue
        if a in bundlers and bundlers[a]['is_bundler']:
            excluded.append(dict(address=a, label_source='controls_human', reason='라벨 충돌: 번들러 영수증 확인'))
            continue
        labels.append(dict(address=a, automation_label=False, label_source='controls_human',
                           reviewer='규칙: v2 사람 행동에 가까움으로 고른 대조군 (사람 확인 아님)',
                           rationale='대조군 사람에 가까움', group='address:' + a, evidence_tx_hashes=per.get(a, [])[:3],
                           to_block=population.get(a, {}).get('to_block')))

    # 4) 대표 10건의 담당자 판정
    md = data / 'random300' / 'selected10.md'
    judged = manager_judgments(md.read_text()) if md.exists() else []
    for a, value in judged:
        lab = manager_label(value)
        if lab is None or a in {x['address'] for x in labels}:
            excluded.append(dict(address=a, label_source='manager_selected10', reason='판정 문구를 자동화 여부로 옮길 수 없음 또는 중복'))
            continue
        labels.append(dict(address=a, automation_label=lab, label_source='manager_selected10', reviewer='기업 담당자',
                           rationale=value, group='address:' + a, evidence_tx_hashes=per.get(a, [])[:3],
                           to_block=population.get(a, {}).get('to_block')))

    split_groups(labels)
    sources = Counter((x['label_source'], x['automation_label']) for x in labels)
    summary = dict(
        generated_at=datetime.now(timezone(timedelta(hours=9))).isoformat(timespec='seconds'),
        code_sha256={f: hashlib.sha256((ROOT / 'data-pipeline' / f).read_bytes()).hexdigest()
                     for f in ('calibration_labels.py', 'screen_addresses.py', 'screen_scoring.py')},
        inputs={p: hashlib.sha256((data / p).read_bytes()).hexdigest() for p in
                (REPORT, SAMPLE, 'direct_evidence/controls_automation.txt', 'direct_evidence/controls_human.txt',
                 'known_arb5/addresses.txt', 'random300/selected10.md')},
        counts={f'{s}:{"positive" if l else "negative"}': n for (s, l), n in sorted(sources.items())},
        splits={s: dict(positive=sum(x['split'] == s and x['automation_label'] for x in labels),
                        negative=sum(x['split'] == s and not x['automation_label'] for x in labels)) for s in ('train', 'validation')},
        excluded=excluded, controls_automation=Counter(controls.values()),
        manager_selected10=dict(file='random300/selected10.md', judgments_found=len(judged),
                                note='표의 담당자 판정 칸이 모두 검토 대기라 사람 판정 라벨 없음' if not judged else None),
        bundler_rule=dict(min_sampled=BUNDLER_MIN_TXS, min_share=BUNDLER_MIN_SHARE, min_senders=BUNDLER_MIN_SENDERS,
                          event_topic=USER_OP_EVENT, entrypoints=sorted(ENTRYPOINTS), checked=bundlers),
        known_screen={r['address']: dict(group=r['group'], score=r.get('scoring', {}).get('score'), records=r.get('records'),
                                         eth_back_coverage=r.get('eth_back_coverage'), fetched_at=r.get('fetched_at'),
                                         to_block=r.get('to_block')) for r in known},
        time_points=dict(random300_to_block=report['collection']['to_block'],
                         known_arb5_fetched_at=sorted({r.get('fetched_at') for r in known}),
                         note='기업 담당자가 알려 준 5개는 300개보다 먼저(종료 블록 기록 없이) 수집한 원문이다'),
        new_requests=new.requests, offline=offline,
        cache_responses=len(list((out / 'cache' / 'responses').glob('*.meta.json'))))  # 이 폴더 캐시에 쌓인 네트워크 응답 수 (지금까지의 총 요청 수)
    return labels, excluded, list(population.values()) + known, summary


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--data', type=Path, default=ROOT.parent / 'radius-data')
    ap.add_argument('--out', type=Path, help='기본: <data>/repro')
    ap.add_argument('--offline', action='store_true', help='네트워크 없이 캐시만 사용')
    args = ap.parse_args()
    out = args.out or args.data / 'repro'
    out.mkdir(parents=True, exist_ok=True)
    key = None if args.offline else env_key('ALCHEMY_API_KEY')
    labels, excluded, population, summary = build(args.data, out, args.offline, key)
    (out / 'calibration_labels.json').write_text(json.dumps(labels, ensure_ascii=False, indent=1) + '\n')
    (out / 'calibration_population.json').write_text(json.dumps(dict(population=population), ensure_ascii=False) + '\n')
    (out / 'calibration_sources.json').write_text(json.dumps(summary, ensure_ascii=False, indent=1) + '\n')
    print('labels:', summary['counts'], 'splits:', summary['splits'], 'excluded:', len(excluded), 'new requests:', summary['new_requests'])


if __name__ == '__main__':
    main()
