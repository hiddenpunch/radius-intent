import sys, rpc
from analyze import analyze
from decode import symbol
rpc.OFFLINE=True
hs=[l.strip() for l in open("../blind_list.txt") if l.strip()]
for arg in sys.argv[1:]:
    i=int(arg.lstrip("B")); f=analyze(hs[i-1]); S=set(f["S"])
    print(f"== B{i:03d} from={f['from'][:8]} to={f['to'][:8]} S={[a[:8] for a in S]} lp_pools={[a[:8] for a in f['lp_pools']]}")
    lpk=[(e['idx'],e['kind'],e['addr'][:8],{k:(v[:8] if isinstance(v,str) else v) for k,v in e.items() if k in('owner','recipient','sender','liq_delta','to','amt0','amt1')}) for e in f['events'] if e['kind'] in ('BurnV3','CollectV3','MintV3','BurnV2','BurnAero','MintV2','ModifyLiquidityV4','FlashBalV2')]
    ev={x[0]:x for x in lpk}
    for fl in f["flows"]:
        while ev and min(ev)<fl[0]:
            k=min(ev); print("     ",ev.pop(k))
        print("  ",fl[0],symbol(fl[1])[:10],fl[2][:8]+("*" if fl[2] in S else ""),"->",fl[3][:8]+("*" if fl[3] in S else ""),fl[4])
    for k in sorted(ev): print("     ",ev[k])
