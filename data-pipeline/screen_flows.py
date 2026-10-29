"""Source-indexed transfer edges for investigation, without ownership inference."""
import hashlib
import json
from collections import Counter


def investigate(raw, source_path):
    digest = hashlib.sha256(source_path.read_bytes()).hexdigest()
    edges = []
    seen = set()
    for direction in ('out', 'in'):
        for index, transfer in enumerate(raw.get(direction, [])):
            # Never collapse distinct logs merely because transaction hashes match.
            uid = transfer.get('uniqueId')
            key = uid or json.dumps(transfer, sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            contract = transfer.get('rawContract') or {}
            edges.append(dict(transaction_hash=transfer.get('hash'), event_id=uid,
                block=transfer.get('blockNum'), timestamp=(transfer.get('metadata') or {}).get('blockTimestamp'),
                sender=transfer.get('from'), recipient=transfer.get('to'), category=transfer.get('category'),
                asset_contract=contract.get('address'), asset_symbol=transfer.get('asset'),
                amount_raw=contract.get('value'), decimals_raw=contract.get('decimal'),
                token_id=transfer.get('erc721TokenId') or transfer.get('tokenId'),
                erc1155_metadata=transfer.get('erc1155Metadata'),
                source_file=str(source_path), source_sha256=digest, source_pointer=f'/{direction}/{index}',
                explorer_url='https://basescan.org/tx/'+transfer.get('hash','')))
    edges.sort(key=lambda e:(e['timestamp'] or '',e['transaction_hash'] or '',e['event_id'] or ''))
    address=raw['address'].lower()
    peers=Counter((e['recipient'] if (e['sender'] or '').lower()==address else e['sender']) for e in edges)
    return dict(address=address, chain_id=8453, to_block=raw.get('to_block'), truncated=raw.get('truncated'),
        scope='Cached incoming/outgoing transfers, including records outside screening common window. Not complete traces or entity attribution.',
        limitations=['One-hop observed transfers only; no same-owner inference.',
                     'No cross-asset amount aggregation or profit inference.',
                     'Zero-value calls retained; edge count is not transaction count.'],
        edges=edges, top_counterparties=[dict(address=a,transfer_events=n) for a,n in peers.most_common(5)])
