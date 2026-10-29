"""Read-only receipt/trace audit of selected-address token-gain signals."""
import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
from datetime import datetime, timezone

import screen_addresses as sa
from pipeline import TRANSFER, V2, V3

WETH = '0x4200000000000000000000000000000000000006'


def native_delta(node, address):
    if node.get('error'):
        return 0
    value = int(node.get('value') or '0x0', 16)
    delta = 0
    if node.get('type', '').upper() in ('CALL', 'CREATE', 'CREATE2', 'SELFDESTRUCT'):
        delta += value if (node.get('to') or '').lower() == address else 0
        delta -= value if (node.get('from') or '').lower() == address else 0
    return delta + sum(native_delta(c, address) for c in node.get('calls', []))


def assess(source, address):
    tx, rc = source.get('transaction'), source.get('receipt')
    if not tx or not rc:
        return dict(status='pending', reason='missing_transaction_or_receipt')
    identity = (tx['hash'].lower() == rc['transactionHash'].lower()
                and tx['from'].lower() == address and rc['from'].lower() == address
                and tx['blockHash'] == rc['blockHash'])
    if not identity:
        return dict(status='pending', reason='identity_mismatch')
    success = int(rc.get('status', '0x0'),16) == 1
    deltas = defaultdict(int)
    swaps = []
    nft_transfers = []
    for log in rc.get('logs', []) if success else []:
        topics = log.get('topics', [])
        if topics and topics[0].lower() in (V2, V3):
            swaps.append(dict(pool=log['address'], log_index=int(log['logIndex'],16)))
        if len(topics) == 4 and topics[0].lower() == TRANSFER and log.get('data') == '0x':
            sender, recipient = '0x'+topics[1][-40:].lower(), '0x'+topics[2][-40:].lower()
            if address in (sender,recipient):
                nft_transfers.append(dict(contract=log['address'],token_id=str(int(topics[3],16)),
                    sender=sender,recipient=recipient,log_index=int(log['logIndex'],16),
                    direction='out' if sender==address else 'in', standard='ERC721_event_shape'))
        if len(topics) == 3 and topics[0].lower() == TRANSFER and len(log.get('data','')) == 66:
            sender, recipient = '0x'+topics[1][-40:].lower(), '0x'+topics[2][-40:].lower()
            amount = int(log['data'],16)
            if sender == address: deltas[log['address'].lower()] -= amount
            if recipient == address: deltas[log['address'].lower()] += amount
    trace = source.get('trace')
    trace_matches = bool(trace and not trace.get('error') and
                         (trace.get('from') or '').lower() == address and
                         (trace.get('to') or '').lower() == (tx.get('to') or '').lower() and
                         int(trace.get('value') or '0x0',16) == int(tx.get('value') or '0x0',16))
    native = native_delta(trace, address) if trace_matches and success else None
    fee = (int(rc['gasUsed'],16)*int(rc['effectiveGasPrice'],16)+int(rc['l1Fee'],16)
           if rc.get('l1Fee') is not None else None)
    combined = None if native is None or fee is None else native + deltas[WETH] - fee
    return dict(status='observed', receipt_success=success, identity_matches=identity,
                token_deltas_raw={k:str(v) for k,v in deltas.items() if v},
                nft_transfer_observations=nft_transfers,
                alternative_explanation='NFT 처분 대금 가능성: 취득 원가·거래 의미 추가 확인' if
                    any(x['direction']=='out' for x in nft_transfers) else None,
                trace_unavailable=source.get('trace_unavailable'),
                recognized_v2_v3_swaps=swaps, recognized_pool_count=len({s['pool'] for s in swaps}),
                trace_identity_matches=trace_matches, native_delta_wei=None if native is None else str(native),
                transaction_fee_wei=None if fee is None else str(fee),
                eth_weth_after_gas_wei=None if combined is None else str(combined),
                limitations=['ETH/WETH 부분 합계이며 다른 자산·재고·정산 주소 손익은 포함하지 않음',
                             'V2/V3 형식 로그 부재는 다른 프로토콜 매매나 아비트라지 부재의 증명이 아님',
                             '공식 풀·거래 직전 가격차·대안 수익원을 검증하지 않음'],
                arbitrage_status='pending')


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--selected-dir',type=Path,required=True)
    ap.add_argument('--addresses',type=Path,required=True)
    ap.add_argument('--offline',action='store_true')
    args=ap.parse_args()
    directory=args.selected_dir/'gain_sources'; directory.mkdir(exist_ok=True)
    al=None if args.offline else sa.Alchemy(sa.env_key('ALCHEMY_API_KEY'))
    jobs=[]
    for address in args.addresses.read_text().split():
        raw=json.loads((args.selected_dir/'raw'/f'{address}.json').read_text())
        flags=sa.extra_flags(sa.to_rows(raw),raw)
        jobs.extend((address,e['tx_hash']) for e in flags.get('same_token_gain_evidence',[]))
    def one(job):
        address,h=job; path=directory/f'{h}.json'
        if path.exists(): source=json.loads(path.read_text())
        elif args.offline: source={}
        else:
            try:
                tx,rc=al.batch([('eth_getTransactionByHash',[h]),('eth_getTransactionReceipt',[h])])
                source=dict(transaction=tx,receipt=rc,fetched_at=datetime.now(timezone.utc).isoformat())
                try: source['trace']=al.call('debug_traceTransaction',[h,{'tracer':'callTracer'}])
                except Exception as exc: source['trace_unavailable']=str(exc)[:200]
            except Exception as exc: source=dict(unavailable=type(exc).__name__)
            path.write_text(json.dumps(source,ensure_ascii=False,indent=2))
        return dict(address=address,tx_hash=h,assessment=assess(source,address),
                    source_file=str(path),source_sha256=hashlib.sha256(path.read_bytes()).hexdigest() if path.exists() else None)
    with ThreadPoolExecutor(4) as ex: results=list(ex.map(one,jobs))
    (args.selected_dir/'gain_audit.json').write_text(json.dumps(results,ensure_ascii=False,indent=2))
    print('gain transactions audited:',len(results))
    for r in results:
        x=r['assessment']; print(r['tx_hash'][:12],x.get('recognized_pool_count'),x.get('eth_weth_after_gas_wei'),x['status'])


if __name__=='__main__': main()
