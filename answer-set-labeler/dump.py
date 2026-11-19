import sys, rpc
from analyze import analyze
from decode import symbol
rpc.OFFLINE = "--offline" in sys.argv
hs=[l.strip() for l in open("../blind_list.txt") if l.strip()]
sh=lambda a:a[:8]
for i,h in enumerate(hs,1):
    f=analyze(h)
    print(f"B{i:03d} {h[:12]} from={sh(f['from'])} to={sh(f['to'])} val={f['value']} gas={f['gas']} oth={f['other_block_txs_touching_S']} ex={[sh(x) for x in f['executors']]} unk={f['unknown_events']}")
    for v,ti,to,ai,ao,idx in f["edges"]:
        print(f"   E {v[:14]:14s} {symbol(ti) if ti!='?' else '?'}->{symbol(to) if to!='?' else '?'} {ai} {ao}")
    print("   Snet", {symbol(t) if not t.startswith('6909') else t[:16]:v for t,v in f['snet_tokens'].items()}, "nativeS", f['native_S'], {sh(a):v for a,v in f['native_by_addr'].items() if v})
    if f['lp_events']: print("   LP", [(k,sh(a),d) for k,a,d in f['lp_events']])
    if f['flash_events'] or f['liq_events']: print("   FL", f['flash_events'], f['liq_events'])
    if f['sinks']: print("   sinks", [(sh(a),{symbol(t):v for t,v in d.items()}) for a,d in f['sinks']])
    if f['sources']: print("   srcs", [(sh(a),{symbol(t):v for t,v in d.items()}) for a,d in f['sources']])
