import rpc, label
from analyze import analyze
from decode import symbol
rpc.OFFLINE=True
hs=[l.strip() for l in open("../blind_list.txt") if l.strip()]
for i,h in enumerate(hs,1):
    r=label.label_one(i,h)
    f=r["_facts"]; S=set(f["S"])
    net=label.s_net(f,S); net={t:v for t,v in net.items() if v}
    nat=f.get("native",{}).get("native",0)
    if r["label"]=="arbitrage":
        venues=r["markets"].split(";")
        generic=[v for v in venues if not v.startswith("v4:") and not v.startswith("bal:") and v not in {e["addr"] for e in f["events"] if e["kind"] in label.SWAP_KINDS} ]
        if generic: print(r["id"],"ARB generic venues",generic)
    if r["label"]=="not_arbitrage" and "순환 없음" in r["note"]:
        pos=[t for t,v in net.items() if v>0]; neg=[t for t,v in net.items() if v<0]
        if (pos and not neg) or (nat>0 and not neg):
            print(r["id"],"NOCYCLE but gain", {symbol(t):v for t,v in net.items()}, "native",nat)
