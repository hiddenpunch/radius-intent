"""Online pass that fills cache/ with every request analyze() needs."""
from concurrent.futures import ThreadPoolExecutor
import traceback
import rpc
from analyze import analyze
hashes = [l.strip() for l in open("../blind_list.txt") if l.strip()]
def go(h):
    try:
        analyze(h); return True
    except Exception:
        traceback.print_exc(); return False
with ThreadPoolExecutor(6) as ex:
    ok = list(ex.map(go, hashes))
print(len(hashes), sum(ok), dict(rpc.STATS))
