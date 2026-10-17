"""Read-only bridge follow-up collection; retain response bytes and request provenance."""
import argparse
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import urllib.error
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parent
TRANSFER = '0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef'


def followups(collector, package, history):
    supplied = json.loads((package / 'data/base-arbitrage/arbitrage-sample.json').read_text())
    sample = json.loads((package / 'data/base-arbitrage/sample.json').read_text())
    sources = {t['hash']: t for t in sample['transactions']}
    wallet = supplied['wallet'].lower()
    results = dict(bridges=[], ethereum_details={}, arbitrum_details={}, errors=[])

    def eth_detail(tx_hash):
        if tx_hash not in results['ethereum_details']:
            base = f'https://eth.blockscout.com/api/v2/transactions/{tx_hash}'
            detail = {'transaction': collector.fetch(base)}
            for kind in ('logs', 'token-transfers', 'internal-transactions'):
                detail[kind] = collector.pages(base+'/'+kind, '0000', 20)
            results['ethereum_details'][tx_hash] = detail

    for bridge in supplied['bridgeInitiations']:
        tx = sources[bridge['hash']]
        row = dict(source=bridge, source_transaction=tx)
        results['bridges'].append(row)
        print('Bridge follow-up', bridge['hash'][:12], flush=True)
        try:
            if 'Across' in bridge['protocol']:
                event = next(e for e in tx['logs'] if e.get('name') in ('FundsDeposited','V3FundsDeposited'))
                args = {p['name']: p['value'] for p in event['explorerDecoded']['parameters']}
                row['source_event'] = args
                status = collector.fetch('https://app.across.to/api/deposit/status?' + urllib.parse.urlencode(dict(originChainId=8453,depositId=args['depositId'])))
                row['lookup'] = status
                fill = status.get('fillTx') or status.get('fillTxnRef')
                if not fill:
                    continue
                if bridge['destinationEvmChainId'] == 1:
                    eth_detail(fill)
                    row['destination_hash'] = fill
                elif bridge['destinationEvmChainId'] == 42161:
                    rpc = 'https://arb1.arbitrum.io/rpc'
                    receipt = collector.rpc(rpc, 'eth_getTransactionReceipt', [fill])
                    row['receipt'] = receipt
                    block = int(receipt['blockNumber'], 16)
                    row['destination_block'] = collector.rpc(rpc,'eth_getBlockByNumber',[hex(block),False])
                    row['destination_hash'] = fill
                    start, end = block-400000, block+400000
                    row['token_window'] = dict(from_block=start,to_block=end,items=[],complete=False,
                        scope='ERC20 Transfer logs involving recipient only; not native/internal/full transaction history')
                    for bound in (start,end):
                        row['token_window'][str(bound)+'_timestamp'] = collector.rpc(rpc,'eth_getBlockByNumber',[hex(bound),False])['timestamp']
                    recipient = '0x'+wallet[2:].zfill(64)
                    for lower in range(start,end+1,30000):
                        for topics in ([TRANSFER,recipient],[TRANSFER,None,recipient]):
                            row['token_window']['items'].extend(collector.rpc(rpc,'eth_getLogs',[dict(fromBlock=hex(lower),toBlock=hex(min(end,lower+29999)),topics=topics)]))
                    row['token_window']['complete'] = True
                    for tx_hash in sorted({l['transactionHash'] for l in row['token_window']['items']}):
                        transaction = collector.rpc(rpc,'eth_getTransactionByHash',[tx_hash])
                        receipt = collector.rpc(rpc,'eth_getTransactionReceipt',[tx_hash])
                        block_data = collector.rpc(rpc,'eth_getBlockByNumber',[receipt['blockNumber'],False])
                        results['arbitrum_details'][tx_hash] = dict(transaction=transaction,receipt=receipt,block=block_data)
            else:
                event = next(e for e in tx['logs'] if e.get('name')=='LogMessagePublished')
                args = {p['name']:p['value'] for p in event['explorerDecoded']['parameters']}
                row['source_event'] = args
                key = f"30/{args['sender'][2:].lower().zfill(64)}/{args['sequence']}"
                row['lookup'] = collector.fetch('https://api.wormholescan.io/api/v1/operations/'+key)
                candidates = []
                # Amount/time is candidate discovery only. The analyzer must match VAA bytes.
                for t in history['histories'].get('token-transfers',{}).get('items',[]):
                    if ((t.get('token') or {}).get('address_hash','').lower() == '0x764a726d9ced0433a8d7643335919deb03a9a935'
                        and t['from']['hash'].lower() == '0x'+'0'*40 and t['to']['hash'].lower()==wallet
                        and t['total']['value']==bridge['amountRaw']
                        and 0 <= (datetime.fromisoformat(t['timestamp'].replace('Z','+00:00'))-datetime.fromisoformat(bridge['timestamp'].replace('Z','+00:00'))).total_seconds() <= 72*3600):
                        candidates.append(t['transaction_hash'])
                        eth_detail(t['transaction_hash'])
                row['destination_candidates'] = sorted(set(candidates))
        except Exception as error:
            row['error'] = str(error)
    # Successful recipient-initiated actions in the investigation window.
    window_start = min(datetime.fromisoformat(b['timestamp'].replace('Z','+00:00')) for b in supplied['bridgeInitiations'])-timedelta(days=1)
    window_end = max(datetime.fromisoformat(b['timestamp'].replace('Z','+00:00')) for b in supplied['bridgeInitiations'])+timedelta(days=1)
    for tx in history['histories'].get('transactions',{}).get('items',[]):
        if (window_start <= datetime.fromisoformat(tx['timestamp'].replace('Z','+00:00')) <= window_end and tx['status']=='ok'
            and tx['from']['hash'].lower()==wallet and tx.get('method') in ('withdraw','burnAndBridge','swap','swapExactAmountIn','bridge','transfer')):
            try:
                eth_detail(tx['hash'])
            except Exception as error:
                results['errors'].append(dict(tx_hash=tx['hash'],error=str(error)))
    return results


class Collector:
    def __init__(self, out):
        self.out = out
        (out / 'responses').mkdir(parents=True, exist_ok=True)
        self.entries = []

    def fetch(self, url, payload=None):
        key = hashlib.sha256((url + json.dumps(payload, sort_keys=True)).encode()).hexdigest()
        body_path = self.out / 'responses' / (key + '.json')
        meta_path = self.out / 'responses' / (key + '.meta.json')
        if body_path.exists() and meta_path.exists():
            meta = json.loads(meta_path.read_text())
            self.entries.append(meta)
            if meta['http_status'] == 200:
                return json.loads(body_path.read_text())
        request = urllib.request.Request(url, data=None if payload is None else json.dumps(payload).encode(),
                                         headers={'User-Agent': 'radius-intent-research/1.0', 'Content-Type': 'application/json'})
        try:
            with urllib.request.urlopen(request, timeout=30) as response:
                body, status = response.read(), response.status
        except urllib.error.HTTPError as error:
            body, status = error.read(), error.code
        meta = dict(url=url, request=payload, http_status=status, retrieved_at=datetime.now(timezone.utc).isoformat(),
                    sha256=hashlib.sha256(body).hexdigest(), file=str(body_path.relative_to(self.out)))
        body_path.write_bytes(body)
        meta_path.write_text(json.dumps(meta, indent=2)+'\n')
        self.entries.append(meta)
        if status != 200:
            raise RuntimeError(f'HTTP {status}: {url}')
        return json.loads(body)

    def rpc(self, url, method, params):
        if method not in ('eth_getTransactionReceipt', 'eth_getBlockByNumber', 'eth_getLogs', 'eth_getTransactionByHash', 'eth_blockNumber'):
            raise ValueError('Read-only RPC method required')
        answer = self.fetch(url, dict(jsonrpc='2.0', id=1, method=method, params=params))
        if 'error' in answer:
            raise RuntimeError(str(answer['error']))
        return answer['result']

    def pages(self, url, start, max_pages):
        rows, cursor, seen = [], None, set()
        for page in range(max_pages):
            response = self.fetch(url + ('?' + urllib.parse.urlencode(cursor) if cursor else ''))
            items = response['items']; rows.extend(items)
            cursor = response.get('next_page_params')
            reached = any(isinstance(t.get('timestamp'),str) and t['timestamp'] < start for t in items)
            if not cursor or reached:
                return dict(items=rows, pages=page+1, reached_start=True, exhausted=not cursor, next_page_params=cursor)
            key = json.dumps(cursor, sort_keys=True)
            if key in seen:
                raise ValueError('Repeated pagination cursor')
            seen.add(key)
        return dict(items=rows, pages=max_pages, reached_start=False, exhausted=False, next_page_params=cursor)


def main(package, out, max_pages):
    supplied = json.loads((package / 'data/base-arbitrage/arbitrage-sample.json').read_text())
    bridges = supplied['bridgeInitiations']
    start = (min(datetime.fromisoformat(b['timestamp'].replace('Z','+00:00')) for b in bridges)-timedelta(days=1)).isoformat()
    wallet = supplied['wallet'].lower()
    collector = Collector(out)
    results = dict(wallet=wallet, window_start=start, histories={}, errors=[])
    try:
        for kind in ('transactions', 'token-transfers', 'internal-transactions'):
            print('Collecting Ethereum', kind, flush=True)
            try:
                result = collector.pages(f'https://eth.blockscout.com/api/v2/addresses/{wallet}/{kind}', start, max_pages)
                results['histories'][kind] = result
                print(kind, len(result['items']), 'reached start:', result['reached_start'], flush=True)
            except Exception as error:
                results['errors'].append(dict(stage=kind, error=str(error)))
    finally:
        (out/'ethereum_history.json').write_text(json.dumps(results,indent=2)+'\n')
        (out/'requests.json').write_text(json.dumps(collector.entries,indent=2)+'\n')
    try:
        detail = followups(collector,package,results)
        (out/'bridge_evidence.json').write_text(json.dumps(detail,indent=2)+'\n')
    finally:
        (out/'requests.json').write_text(json.dumps(collector.entries,indent=2)+'\n')


if __name__ == '__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--package',type=Path,required=True)
    ap.add_argument('--out',type=Path,default=ROOT/'audit-output/bridge-trace')
    ap.add_argument('--max-pages',type=int,default=30)
    args=ap.parse_args()
    main(args.package,args.out,args.max_pages)
