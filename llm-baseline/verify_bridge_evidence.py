"""Verify bridge linkage from saved evidence, separately from intent/profitability."""
import argparse
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TRANSFER = '0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef'
FILLED = '0x44b559f101f8fbcc8a0ea43fa91a05a729a5ea6e14a7c75aa750374690137208'
ADAPTER = '0x6c49e1ecfbe1ab0184ddf5f2200b58827293940f'
RELAYER = '0x27428dd2d3dd32a4d7f7c497eaaa23130d894911'
WORMHOLE_CHAINS = {1: 2, 8453: 30}
RELAYERS = {1: RELAYER, 8453: '0x706f82e9bb5b0813501714ab5974216704980e31'}
XPOKT = '0x764a726d9ced0433a8d7643335919deb03a9a935'
WPOKT = '0x67f4c72a50f8df6487720261e188f2abe83f57d7'
SPOKES = {1:'0x5c7bcd6e7de5423a257d81b442095a1a6ced35c5',42161:'0xe35e9842fceaca96570b734083f4a58e8f7c5f2a'}
ZERO = '0x'+'0'*40


def address(value):
    value = value.lower()
    if not value.startswith('0x') or len(value) not in (42,66):
        raise ValueError('Invalid EVM address')
    int(value[2:],16)
    if len(value)==66 and value[2:26] != '0'*24:
        raise ValueError('Non-EVM bytes32 cannot be truncated')
    return '0x'+value[-40:]


def params(decoded):
    return {p['name']:p['value'] for p in (decoded or {}).get('parameters',[])}


def parse_vaa(encoded):
    raw=bytes.fromhex(encoded.removeprefix('0x'))
    if len(raw)<6 or raw[0]!=1:
        raise ValueError('Unsupported/truncated VAA')
    offset=6+66*raw[5]
    body=raw[offset:]
    if len(body)<51:
        raise ValueError('Truncated VAA body')
    return dict(emitter_chain=int.from_bytes(body[8:10],'big'),emitter='0x'+body[10:42].hex(),
                sequence=str(int.from_bytes(body[42:50],'big')),payload='0x'+body[51:].hex())


def fill_event(log):
    if log['topics'][0].lower()!=FILLED or len(log['topics'])!=4:
        raise ValueError('Unsupported fill event')
    data=log['data'].removeprefix('0x')
    if len(data)!=15*64:
        raise ValueError('Unexpected FilledRelay ABI size')
    words=[data[i:i+64] for i in range(0,len(data),64)]
    return dict(originChainId=str(int(log['topics'][1],16)), depositId=str(int(log['topics'][2],16)),
        inputToken=address('0x'+words[0]),outputToken=address('0x'+words[1]),
        inputAmount=str(int(words[2],16)),outputAmount=str(int(words[3],16)),
        depositor=address('0x'+words[8]),recipient=address('0x'+words[9]),
        updatedRecipient=address('0x'+words[11]),updatedOutputAmount=str(int(words[13],16)))


def source_ok(row):
    tx=row['source_transaction']
    return tx['status']=='ok' and tx['hash'].lower()==row['source']['hash'].lower()


def verify_wormhole(row, detail, *, source_chain=8453):
    tx=detail['transaction']; src=row['source']; event=row['source_event']
    destination_chain = src['destinationEvmChainId']
    source_wormhole = WORMHOLE_CHAINS[source_chain]
    relayer = RELAYERS[destination_chain]
    checks=dict(source_success=source_ok(row),destination_success=tx['status']=='ok',
                relayer_target=address(tx['to']['hash'])==relayer,
                source_adapter=address(row['source_transaction']['to'])==ADAPTER,
                destination_chain=destination_chain != source_chain)
    vaa=parse_vaa(params(tx['decoded_input'])['encodedDeliveryVAA'])
    checks['vaa_emitter_chain']=vaa['emitter_chain']==source_wormhole
    checks['vaa_emitter']=address(vaa['emitter'])==address(event['sender'])
    checks['vaa_sequence']=vaa['sequence']==event['sequence']
    checks['vaa_payload']=vaa['payload'].lower()==event['payload'].lower()
    checks['delivery_event']=False; checks['mint_event']=False; checks['bridge_in_event']=False
    locators=[]
    for log in detail['logs']['items']:
        decoded=log.get('decoded') or {}; p=params(decoded)
        emitter=address(log['address']['hash']); name=decoded.get('method_call','').split('(')[0]
        if name=='Delivery' and emitter==relayer:
            match=(p.get('sourceChain')==str(source_wormhole) and p.get('sequence')==event['sequence']
                   and p.get('status')=='0' and address(p['recipientContract'])==ADAPTER)
            checks['delivery_event'] |= match
            if match:locators.append(log.get('index'))
        if name=='Transfer' and emitter==XPOKT:
            match=(address(p['from'])==ZERO and address(p['to'])==address(src['recipient']) and p['value']==src['amountRaw'])
            checks['mint_event'] |= match
            if match:locators.append(log.get('index'))
        if name=='BridgedIn' and emitter==ADAPTER:
            checks['bridge_in_event'] |= (p['srcChainId']==str(source_wormhole) and address(p['tokenReceiver'])==address(src['recipient']) and p['amount']==src['amountRaw'])
    return dict(confirmed=all(checks.values()),checks=checks,destination_tx=tx['hash'],
                timestamp=tx['timestamp'],received_asset=XPOKT,received_raw=src['amountRaw'],
                source_message=dict(chain=source_wormhole,emitter=event['sender'],sequence=event['sequence']),log_indices=locators,
                native_transfer_verified=None,evidence_basis='successful destination transaction + VAA body + delivery + mint logs; signatures not independently reverified')


def verify_across(row, detail=None):
    src=row['source']; source=row['source_event']; lookup=row['lookup']; chain=src['destinationEvmChainId']
    checks=dict(source_success=source_ok(row),lookup_source_hash=(lookup.get('depositTxHash') or lookup.get('depositTxnRef','')).lower()==src['hash'].lower(),
        lookup_chain=lookup.get('originChainId')==8453 and lookup.get('destinationChainId')==chain,
        lookup_deposit=str(lookup.get('depositId'))==source['depositId'],lookup_filled=lookup.get('status')=='filled',
        source_destination=int(source['destinationChainId'])==chain)
    if detail:
        tx=detail['transaction']; logs=detail['logs']['items']
        checks['destination_success']=tx['status']=='ok'
        checks['destination_hash']=tx['hash'].lower()==row['destination_hash'].lower()
        time=tx['timestamp']
    else:
        receipt=row['receipt']; logs=receipt['logs']
        checks['destination_success']=receipt['status']=='0x1'
        checks['destination_hash']=receipt['transactionHash'].lower()==row['destination_hash'].lower()
        time=datetime.fromtimestamp(int(row['destination_block']['timestamp'],16),timezone.utc).isoformat()
    checks['fill_matches']=False; actual=None
    for log in logs:
        emitter=log['address']['hash'] if isinstance(log['address'],dict) else log['address']
        if address(emitter)!=SPOKES[chain] or log['topics'][0].lower()!=FILLED:
            continue
        fill=fill_event(log)
        match=fill['originChainId']=='8453' and fill['depositId']==source['depositId']
        match &= all(fill[k]==source[k] for k in ('inputAmount','outputAmount'))
        match &= all(fill[k]==address(source[k]) for k in ('inputToken','outputToken','depositor','recipient'))
        match &= fill['updatedRecipient']==address(source['recipient']) and fill['updatedOutputAmount']==source['outputAmount']
        checks['fill_matches'] |= match
        if match:actual=fill
    native=False if detail else None
    if detail:
        native=any(t['success'] and not t.get('error') and t['type']=='call'
                   and address(t['from']['hash'])==SPOKES[chain]
                   and address(t['to']['hash'])==address(source['recipient']) and t['value']==source['outputAmount']
                   for t in detail['internal-transactions']['items'])
    return dict(confirmed=all(checks.values()),checks=checks,destination_tx=row['destination_hash'],timestamp=time,
        protocol_output_asset=address(source['outputToken']),
        fulfilled_amount_raw=actual['updatedOutputAmount'] if actual else None,
        received_asset='native:1' if native else None,
        received_raw=actual['updatedOutputAmount'] if actual and native else None,
        native_transfer_verified=native,source_message=dict(chain=8453,deposit_id=source['depositId']),
        evidence_basis='official SpokePool successful FilledRelay matched to source; Ethereum native call checked separately',
        limitation=None if native else 'Arbitrum native receipt not independently traced; output asset is the protocol-denominated WETH')


def analyze(directory):
    evidence=json.loads((directory/'bridge_evidence.json').read_text())
    history=json.loads((directory/'ethereum_history.json').read_text())
    wallet=history['wallet']; results=[]
    for row in evidence['bridges']:
        src=row['source']; result=dict(source_tx=src['hash'],source_time=src['timestamp'],protocol=src['protocol'],destination_chain=src['destinationEvmChainId'],
                                      arbitrage='unverified',bridge_purpose='unknown',net_profit=None)
        try:
            if 'Across' in src['protocol']:
                checked=verify_across(row,evidence['ethereum_details'].get(row.get('destination_hash')))
                result['verification']=checked
            else:
                candidates=[verify_wormhole(row,evidence['ethereum_details'][h]) for h in row.get('destination_candidates',[])]
                confirmed=[c for c in candidates if c['confirmed']]
                result['verification']=confirmed[0] if len(confirmed)==1 else dict(confirmed=False,candidates=candidates,reason='no_unique_verified_match')
            verified=result['verification']
            if verified['confirmed']:
                stamp=datetime.fromisoformat(verified['timestamp'].replace('Z','+00:00'))
                source_stamp=datetime.fromisoformat(src['timestamp'].replace('Z','+00:00'))
                result['delay_seconds']=(stamp-source_stamp).total_seconds()
                if src['destinationEvmChainId']==1:
                    actions=[]
                    for t in history['histories']['transactions']['items']:
                        delta=(datetime.fromisoformat(t['timestamp'].replace('Z','+00:00'))-stamp).total_seconds()
                        if abs(delta)>86400 or t['status']!='ok' or address(t['from']['hash'])!=wallet:
                            continue
                        tokens=[]
                        for tr in history['histories']['token-transfers']['items']:
                            asset=(tr.get('token') or {}).get('address_hash','').lower()
                            if tr['transaction_hash']==t['hash'] and asset in (XPOKT,WPOKT):
                                amount=int(tr['total']['value'])*((address(tr['to']['hash'])==wallet)-(address(tr['from']['hash'])==wallet))
                                tokens.append(dict(asset=asset,delta_raw=str(amount),log_index=tr['log_index']))
                        actions.append(dict(tx_hash=t['hash'],timestamp=t['timestamp'],seconds_from_receipt=delta,
                            method=t.get('method'),native_value_wei=t['value'],token_movements=tokens,
                            interpretation='observed action; funds fungible, causal allocation not proven'))
                    result['surrounding_actions']=sorted(actions,key=lambda a:a['timestamp'])
                else:
                    window=row.get('token_window',{})
                    result['surrounding_token_scope']={k:v for k,v in window.items() if k!='items'}
                    unique={(l['transactionHash'],l['logIndex']):l for l in window.get('items',[])}
                    result['surrounding_token_logs']=list(unique.values())
                    actions=[]
                    for tx_hash,detail in evidence.get('arbitrum_details',{}).items():
                        receipt=detail['receipt']; tx=detail['transaction']
                        if receipt['status']!='0x1' or address(tx['from'])!=wallet:
                            continue
                        time=datetime.fromtimestamp(int(detail['block']['timestamp'],16),timezone.utc)
                        totals=Counter()
                        for log in receipt['logs']:
                            if log['topics'][0].lower()==TRANSFER and len(log['topics'])==3 and len(log['data'])==66:
                                totals[address(log['address'])]+=int(log['data'],16)*((address(log['topics'][2])==wallet)-(address(log['topics'][1])==wallet))
                        actions.append(dict(tx_hash=tx_hash,timestamp=time.isoformat(),seconds_from_receipt=(time-stamp).total_seconds(),
                            native_value_wei=str(int(tx['value'],16)),selector=tx['input'][:10],
                            token_deltas_raw={a:str(v) for a,v in totals.items() if v},
                            interpretation='signed value and receipt token movements; no paired-market or profit inference'))
                    result['surrounding_actions']=sorted(actions,key=lambda a:a['timestamp'])
                result['missing_for_strategy']=['paired_counter_market_trades','pre_trade_inventory','contemporaneous_market_prices','complete_cost_accounting']
        except (KeyError,ValueError,TypeError) as error:
            result['verification']=dict(confirmed=False,error=str(error))
        results.append(result)
    report=dict(bridges=results,confirmed=sum(r['verification']['confirmed'] for r in results),
        history_coverage={k:{f:v[f] for f in ('pages','reached_start','exhausted')} for k,v in history['histories'].items()},
        input_sha256=hashlib.sha256((directory/'bridge_evidence.json').read_bytes()).hexdigest(),
        checker_sha256=hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        limitations=['Confirmation is limited to collected provider evidence, not independent consensus validation',
                     'No automatic promotion to an arbitrage/ownership/profitability label'])
    (directory/'verified_bridges.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    for row in results:
        v=row['verification'];print(row['source_tx'][:12],v['confirmed'],v.get('destination_tx'),row.get('delay_seconds'),v.get('error'))
    return report


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('directory',type=Path)
    analyze(ap.parse_args().directory)
