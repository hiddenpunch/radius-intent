import sys, rpc
from decode import decode, symbol, BY_TOPIC
rpc.OFFLINE=True
hs=[l.strip() for l in open("../blind_list.txt") if l.strip()]
for arg in sys.argv[1:]:
    i=int(arg.lstrip("B")); h=hs[i-1]
    rc=rpc.result("eth_getTransactionReceipt",[h]); tx=rpc.result("eth_getTransactionByHash",[h])
    print(f"== B{i:03d} {h} from={rc['from']} to={rc['to']} value={int(tx['value'],16)} input={tx['input'][:10]} block={int(rc['blockNumber'],16)} idx={int(rc['transactionIndex'],16)}")
    for e in decode(rc):
        k=e['kind']; a=e['addr'][:10]
        if k=="Transfer": print(f"  {e['idx']:3d} T {symbol(e['token']):10s} {e['src'][:10]} -> {e['dst'][:10]} {e['amt']}")
        elif k in("Deposit","Withdrawal"): print(f"  {e['idx']:3d} {k} {e['who'][:10]} {e['amt']}")
        elif k is None:
            l=rc['logs'][[int(x['logIndex'],16) for x in rc['logs']].index(e['idx'])]
            print(f"  {e['idx']:3d} ?? {a} t0={l['topics'][0][:10]} ntop={len(l['topics'])} {' '.join(t[-40:][:10] for t in l['topics'][1:])}")
        else:
            d={x:y for x,y in e.items() if x not in('idx','addr','kind')}
            print(f"  {e['idx']:3d} {k} @{a} {d}")
