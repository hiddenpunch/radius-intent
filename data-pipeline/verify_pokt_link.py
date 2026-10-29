"""POKT Lockbox + Ethereum→Base VAA evidence. Public read-only collection; offline replay.

python3 data-pipeline/verify_pokt_link.py --collect
python3 data-pipeline/verify_pokt_link.py  # no network; verify checked-in evidence

Source-code review is pinned by SHA256, not guessed from matching contract names.
The reviewed Lockbox transfers and mints/burns the same raw amount in both directions.
Explorer verification + exact historical runtime bytecode tie that review to deployment.
VAA signatures are not independently verified; successful delivery is the on-chain check.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

from verify_pokt import CASE, selector, keccak256, word, as_address, EIP1967_IMPL
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'llm-baseline'))
from collect_bridge_evidence import Collector
from verify_bridge_evidence import (verify_wormhole, parse_vaa, params, address,
                                   ADAPTER, RELAYERS, XPOKT, WPOKT, ZERO, TRANSFER)

ROOT = Path(__file__).resolve().parent
EVIDENCE = ROOT / 'pokt_link_evidence.json'
LOCKBOX = '0xd32f55975ceb7421129b0222438d9517051c3c8f'
LOCK_TX = '0xcff89e1daee8cd7c56f755cf3bc1388d6cf76a078053881e3c5341cb4c3bfc21'
SOURCE_TX = '0xc6c36714190cfa9104da071a9f0e0b134d99c0bcb3f9fcc1e664e1b82160679f'
DEST_TX = '0x3b973b58200fa4cad3c76071fa76b46a3ff70696d37e06f472bb13b1d77b4538'
CORE_ETH = '0x98f3c9e6e3face36baad05fe09d375ef1464288b'
SOURCE_REVIEW = '0f792e53c9f44ce8d4dd7469c8aec4caf4612f317309789c5fe35a95eb3bfaad'
EXPECTED_IMPLEMENTATIONS = {
    'xpokt': '0x0384e7a82b7a9cf1788a782fdccc775bfc8c8105',
    'adapter': '0xece4abe44dd13cc605725cc50b3b7bb6dd91864e',
}
RPC = {1: 'https://eth.drpc.org', 8453: 'https://mainnet.base.org'}


def topic(signature):
    return '0x' + keccak256(signature.encode()).hex()


def dynamic_bytes(data, index):
    raw = bytes.fromhex(data.removeprefix('0x'))
    offset = word(data, index)
    if offset % 32 or offset + 32 > len(raw):
        raise ValueError('Invalid ABI offset')
    size = int.from_bytes(raw[offset:offset + 32], 'big')
    if offset + 32 + size > len(raw):
        raise ValueError('Truncated ABI bytes')
    return '0x' + raw[offset + 32:offset + 32 + size].hex()


def decoded(name, values):
    return dict(method_call=name + '()', parameters=[dict(name=k, value=str(v)) for k, v in values.items()])


def normalize_base(tx, receipt, timestamp):
    """Decode raw RPC logs/input needed by the existing shared VAA verifier."""
    if tx['input'][:10] != selector('deliver(bytes[],bytes,address,bytes)'):
        raise ValueError('Unexpected Relayer method')
    vaa = dynamic_bytes('0x' + tx['input'][10:], 1)
    logs = []
    for log in receipt['logs']:
        ts, data = log['topics'], log['data']
        values, name = {}, ''
        if ts[0] == TRANSFER and len(ts) == 3 and len(data) == 66:
            name, values = 'Transfer', dict(zip(('from', 'to', 'value'), (address(ts[1]), address(ts[2]), word(data))))
        elif ts[0] == topic('BridgedIn(uint256,address,uint256)') and len(ts) == 3:
            name, values = 'BridgedIn', dict(srcChainId=int(ts[1], 16), tokenReceiver=address(ts[2]), amount=word(data))
        elif ts[0] == topic('Delivery(address,uint16,uint64,bytes32,uint8,uint256,uint8,bytes,bytes)') and len(ts) == 4:
            name, values = 'Delivery', dict(recipientContract=address(ts[1]), sourceChain=int(ts[2], 16),
                                           sequence=int(ts[3], 16), status=word(data, 1))
        logs.append(dict(address=dict(hash=log['address']), decoded=decoded(name, values), index=int(log['logIndex'], 16)))
    return dict(transaction=dict(hash=tx['hash'], status='ok' if receipt['status'] == '0x1' else 'error',
                                 to=dict(hash=tx['to']), timestamp=timestamp,
                                 decoded_input=decoded('deliver', dict(encodedDeliveryVAA=vaa))),
                logs=dict(items=logs))


def transfer_count(logs, token, sender, recipient, amount):
    return sum(address(l['address']['hash'] if isinstance(l['address'], dict) else l['address']) == token
               and [t for t in l['topics'] if t] == [TRANSFER, '0x'+sender[2:].zfill(64), '0x'+recipient[2:].zfill(64)]
               and len(l['data']) == 66 and word(l['data']) == amount for l in logs)


def collect(out):
    c = Collector(out)
    doc = dict(version='pokt-link-v1', collected_at=datetime.now(timezone.utc).isoformat())

    def rpc(chain, method, args):
        if method not in {'eth_call', 'eth_getCode', 'eth_getStorageAt', 'eth_getTransactionByHash', 'eth_getTransactionReceipt', 'eth_getBlockByNumber'}:
            raise ValueError('Read-only RPC required')
        answer = c.fetch(RPC[chain], dict(jsonrpc='2.0', id=1, method=method, params=args))
        if 'error' in answer or answer.get('result') is None:
            raise ValueError(f'{method}: {answer.get("error", "missing result")}')
        return answer['result']

    def call(chain, token, sig, block, args=''):
        return rpc(chain, 'eth_call', [dict(to=token, data=selector(sig)+args), hex(block)])

    doc['contract'] = c.fetch(f'https://eth.blockscout.com/api/v2/smart-contracts/{LOCKBOX}')
    for name, tx_hash in [('lockbox', LOCK_TX), ('source', SOURCE_TX)]:
        url = f'https://eth.blockscout.com/api/v2/transactions/{tx_hash}'
        doc[name] = dict(transaction=c.fetch(url), logs=c.pages(url+'/logs', '0000', 20))
    doc['destination'] = dict(transaction=rpc(8453, 'eth_getTransactionByHash', [DEST_TX]),
                              receipt=rpc(8453, 'eth_getTransactionReceipt', [DEST_TX]))
    doc['destination']['block'] = rpc(8453, 'eth_getBlockByNumber', [doc['destination']['receipt']['blockNumber'], False])
    doc['historical'] = []
    # Check configuration at the original trade AND the later evidence transaction.
    for chain, block in sorted({(1, CASE['eth']['block']), (1, doc['lockbox']['transaction']['block_number']),
                                (1, doc['source']['transaction']['block_number']), (8453, CASE['base']['block']),
                                (8453, int(doc['destination']['receipt']['blockNumber'], 16))}):
        remote = 30 if chain == 1 else 2
        args = f'{remote:064x}'
        row = dict(chain_id=chain, block=block, xpokt_decimals=call(chain, XPOKT, 'decimals()', block),
                   adapter_token=call(chain, ADAPTER, 'xERC20()', block),
                   relayer=call(chain, ADAPTER, 'wormholeRelayer()', block),
                   target=call(chain, ADAPTER, 'targetAddress(uint16)', block, args),
                   trusted=call(chain, ADAPTER, 'isTrustedSender(uint16,address)', block, args+ADAPTER[2:].zfill(64)))
        row['proxies'] = {}
        for role, proxy in [('xpokt', XPOKT), ('adapter', ADAPTER)]:
            slot = rpc(chain, 'eth_getStorageAt', [proxy, EIP1967_IMPL, hex(block)])
            implementation = as_address(slot)
            row['proxies'][role] = dict(proxy=proxy, implementation_slot=slot,
                implementation_code=rpc(chain, 'eth_getCode', [implementation, hex(block)]))
        if chain == 1:
            row.update(lockbox_code=rpc(chain, 'eth_getCode', [LOCKBOX, hex(block)]),
                       lockbox_erc20=call(chain, LOCKBOX, 'ERC20()', block),
                       lockbox_xerc20=call(chain, LOCKBOX, 'XERC20()', block),
                       wpokt_decimals=call(chain, WPOKT, 'decimals()', block))
        doc['historical'].append(row)
    doc['provenance'] = c.entries
    return doc


def proxy_history(rows):
    """Supplementary observation, separate from token-identity proof.

    Same address alone is insufficient. Compare implementation runtime bytes across
    collected historical points. This does not prove no upgrades between points,
    nor audit the implementation source or its upgrade authority.
    """
    snapshots, codes = [], {role: [] for role in EXPECTED_IMPLEMENTATIONS}
    complete = bool(rows)
    for row in rows:
        for role, expected in EXPECTED_IMPLEMENTATIONS.items():
            entry = dict(chain_id=row['chain_id'], block=row['block'], role=role,
                         proxy=XPOKT if role == 'xpokt' else ADAPTER)
            try:
                p = row['proxies'][role]
                implementation = as_address(p['implementation_slot'])
                code = bytes.fromhex(p['implementation_code'].removeprefix('0x'))
                if p['proxy'] != entry['proxy'] or implementation == ZERO or not code:
                    raise ValueError('Missing implementation or non-contract code')
                entry.update(status='observed', implementation=implementation,
                             matches_reported_address=implementation == expected,
                             runtime_sha256=hashlib.sha256(code).hexdigest())
                codes[role].append(code)
            except (KeyError, ValueError, TypeError) as error:
                complete = False
                entry.update(status='pending', reason=str(error))
            snapshots.append(entry)
    return dict(status='observed' if complete else 'pending', snapshots=snapshots,
                runtime_equal_at_observed_blocks={role: bool(values) and len(values)==len(rows)
                    and len(set(values))==1 for role, values in codes.items()},
                scope='Historical block-end snapshots only; not latest state or proof of no intervening upgrades',
                source_code_audited=False)


def derive(doc):
    checks = {}
    try:
        contract, lock, source, dest = (doc[k] for k in ('contract', 'lockbox', 'source', 'destination'))
        ltx, stx, dtx, receipt = lock['transaction'], source['transaction'], dest['transaction'], dest['receipt']
        checks['reviewed_fixed_ratio_source'] = (contract['is_verified'] is True
            and (contract['is_fully_verified'] is True or
                 (contract['is_partially_verified'] is True and contract['is_verified_via_sourcify'] is True))
            and contract.get('is_changed_bytecode') is False
            and contract.get('proxy_type') is None and not contract.get('implementations')
            and hashlib.sha256(contract['source_code'].encode()).hexdigest() == SOURCE_REVIEW)
        checks['lockbox_success_identity'] = (ltx['status'] == 'ok' and ltx['hash'] == LOCK_TX
            and address(ltx['to']['hash']) == LOCKBOX and address(ltx['from']['hash']) == CASE['trader']
            and ltx['raw_input'] == selector('deposit(uint256)') + f'{149994000000:064x}')
        checks['complete_logs'] = lock['logs']['exhausted'] is True and source['logs']['exhausted'] is True
        for name, bundle in [('lockbox', lock), ('source', source)]:
            logs, tx = bundle['logs']['items'], bundle['transaction']
            checks[name+':log_identity'] = (bool(logs) and len({l['index'] for l in logs}) == len(logs)
                and all(l['transaction_hash'] == tx['hash'] and l['block_number'] == tx['block_number'] for l in logs))
        checks['destination_log_identity'] = (bool(receipt['logs'])
            and len({l['logIndex'] for l in receipt['logs']}) == len(receipt['logs'])
            and all(l['transactionHash'] == DEST_TX and l['blockHash'] == receipt['blockHash']
                    and l['blockNumber'] == receipt['blockNumber'] and not l.get('removed', False) for l in receipt['logs']))
        checks['lockbox_deposit_transfer'] = transfer_count(lock['logs']['items'], WPOKT, CASE['trader'], LOCKBOX, 149994000000) == 1
        checks['lockbox_mint_transfer'] = transfer_count(lock['logs']['items'], XPOKT, ZERO, CASE['trader'], 149994000000) == 1
        checks['source_identity'] = (stx['hash'] == SOURCE_TX and stx['status'] == 'ok'
            and address(stx['from']['hash']) == CASE['trader'] and address(stx['to']['hash']) == ADAPTER
            and stx['raw_input'] == selector('bridge(uint256,uint256,address)') + f'{30:064x}{200000000000:064x}' + CASE['trader'][2:].zfill(64))
        checks['source_burn'] = transfer_count(source['logs']['items'], XPOKT, CASE['trader'], ZERO, 200000000000) == 1
        checks['destination_identity'] = (dtx['hash'] == receipt['transactionHash'] == DEST_TX
            and dtx['blockHash'] == receipt['blockHash'] == dest['block']['hash']
            and dtx['blockNumber'] == receipt['blockNumber'] == dest['block']['number']
            and dtx['to'].lower() == receipt['to'].lower())
        messages = [l for l in source['logs']['items'] if address(l['address']['hash']) == CORE_ETH
                    and l['topics'][0] == topic('LogMessagePublished(address,uint64,uint32,bytes,uint8)')]
        if len(messages) != 1:
            raise ValueError('Need exactly one source message')
        message = messages[0]
        event = dict(sender=address(message['topics'][1]), sequence=str(word(message['data'])), payload=dynamic_bytes(message['data'], 2))
        checks['source_relayer'] = event['sender'] == RELAYERS[1]
        stamp = datetime.fromtimestamp(int(dest['block']['timestamp'],16), timezone.utc).isoformat()
        detail = normalize_base(dtx, receipt, stamp)
        row = dict(source=dict(hash=SOURCE_TX, destinationEvmChainId=8453, recipient=CASE['trader'], amountRaw='200000000000'),
                   source_transaction=dict(hash=stx['hash'], status=stx['status'], to=stx['to']['hash']), source_event=event)
        bridge = verify_wormhole(row, detail, source_chain=1)
        checks['vaa_delivery_mint'] = bridge['confirmed']
        # Delivery payload: type(1), destination chain(2), target(32), payload length(4), payload.
        payload = bytes.fromhex(parse_vaa(params(detail['transaction']['decoded_input'])['encodedDeliveryVAA'])['payload'][2:])
        checks['message_destination_payload'] = (len(payload) >= 103 and payload[0] == 1
            and int.from_bytes(payload[1:3], 'big') == 30 and address('0x'+payload[3:35].hex()) == ADAPTER
            and int.from_bytes(payload[35:39], 'big') == 64
            and address('0x'+payload[39:71].hex()) == CASE['trader']
            and int.from_bytes(payload[71:103], 'big') == 200000000000)
        expected = {(1, CASE['eth']['block']), (1, ltx['block_number']), (1, stx['block_number']),
                    (8453, CASE['base']['block']), (8453, int(receipt['blockNumber'], 16))}
        checks['historical_coverage'] = {(r['chain_id'], r['block']) for r in doc['historical']} == expected
        for r in doc['historical']:
            key = f"{r['chain_id']}:{r['block']}"
            checks[key+':token_and_bridge_configuration'] = (as_address(r['adapter_token']) == XPOKT
                and as_address(r['relayer']) == RELAYERS[r['chain_id']] and as_address(r['target']) == ADAPTER
                and word(r['trusted']) == 1 and word(r['xpokt_decimals']) == 6)
            if r['chain_id'] == 1:
                checks[key+':lockbox_runtime_and_tokens'] = (r['lockbox_code'].lower() == contract['deployed_bytecode'].lower()
                    and as_address(r['lockbox_erc20']) == WPOKT and as_address(r['lockbox_xerc20']) == XPOKT
                    and word(r['wpokt_decimals']) == 6)
        checks['bridge_after_original_case'] = stx['block_number'] > CASE['eth']['block']
        return dict(same_asset=True if all(checks.values()) else None, checks=checks, bridge=bridge,
                    lockbox_amount_raw='149994000000', bridge_amount_raw='200000000000',
                    transactions=dict(lockbox=LOCK_TX, source=SOURCE_TX, destination=DEST_TX),
                    proxy_history=proxy_history(doc['historical']),
                    scope='Token conversion relationship at recorded blocks; not proof of paired trading intent or profit',
                    limitations=['Sourcify partial match (executable bytecode, not exact metadata); explorer source + historical runtime comparison, no independent compilation or consensus verification',
                                 'VAA body matched and successful on-chain delivery checked; guardian signatures not independently reverified',
                                 'Later bridge/deposit transactions support token identity, not funding of the earlier Base sell',
                                 'Upgradeable token/adapter: implementation observations are historical block-end snapshots, not latest state or a full upgrade history'])
    except (KeyError, ValueError, TypeError, IndexError) as error:
        return dict(same_asset=None, checks=checks, error=str(error))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--collect', action='store_true')
    ap.add_argument('--evidence', type=Path, default=EVIDENCE)
    ap.add_argument('--cache', type=Path, default=ROOT/'output/pokt-link')
    args = ap.parse_args()
    doc = collect(args.cache) if args.collect else json.loads(args.evidence.read_text())
    result = derive(doc)
    if args.collect:
        doc['findings'] = result
        args.evidence.write_text(json.dumps(doc, ensure_ascii=False, indent=2)+'\n')
    elif doc['findings'] != result:
        raise SystemExit('Saved findings differ from offline replay')
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
