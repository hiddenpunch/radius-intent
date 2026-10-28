"""Offline verification of selected report provenance, calculations and evidence coverage."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import screen_addresses as sa
from audit_screen_gains import assess


def validate(report, raw_dir):
    checks=[]
    def check(name, passed, address=None): checks.append(dict(check=name,passed=bool(passed),address=address))
    for file, expected in report['code_sha256'].items():
        check('code_sha256:'+file,hashlib.sha256((sa.ROOT/file).read_bytes()).hexdigest()==expected)
    for case in report['selected']:
        r=case['current']; a=r['address']; path=raw_dir/f'{a}.json'; raw=json.loads(path.read_text())
        check('source_sha256',hashlib.sha256(path.read_bytes()).hexdigest()==r['source_sha256'],a)
        now=sa.screen(a,raw)
        for key in ('outgoing','flags','rules','eth_back_coverage','outgoing_by_hour_kst'):
            check('reproduce:'+key,now[key]==r[key],a)
        from screen_flows import investigate
        from screen_scoring import score
        check('reproduce:fund_flow', investigate(raw,path)==r.get('fund_flow'),a)
        check('reproduce:scoring', score(now,r.get('episode_review'))==r['scoring'],a)
        check('review_digest',hashlib.sha256(json.dumps(r.get('episode_review'),sort_keys=True,ensure_ascii=False).encode()).hexdigest()==r.get('episode_review_sha256'),a)
        hours=r['outgoing_by_hour_kst']; count=sum(hours)
        entropy=-sum(n/count*math.log(n/count) for n in hours if n)/math.log(24) if count else 0
        check('hour_sum',count==r['outgoing'],a)
        check('entropy',abs(entropy-r['rules']['allday']['even'])<1e-10,a)
        for h,e in raw.get('eth_back_evidence',{}).items():
            if e['status']=='estimated':
                rc=e['receipt']; fee=int(rc['gasUsed'],16)*int(rc['effectiveGasPrice'],16)+int(rc['l1Fee'],16)
                estimate=int(e['balance_after_raw'],16)-int(e['balance_before_raw'],16)+fee
                check('balance_formula:'+h,str(estimate)==raw['eth_back'][h]==e['estimated_received_wei'] and str(fee)==e['fee_wei'],a)
                check('receipt_identity:'+h,rc['transactionHash'].lower()==h.lower() and
                      int(rc['blockNumber'],16)==e['block_number'] and rc['from'].lower()==a,a)
        for audit in r.get('gain_audit',[]):
            source=Path(audit['source_file'])
            check('gain_source_sha256:'+audit['tx_hash'],hashlib.sha256(source.read_bytes()).hexdigest()==audit['source_sha256'],a)
            check('gain_audit:'+audit['tx_hash'],assess(json.loads(source.read_text()),a)==audit['assessment'],a)
        check('no_truth_promotion',r['ground_truth_label'] is None and r['arbitrage_status']=='unverified',a)
    return dict(passed=all(c['passed'] for c in checks),checks=checks,
                scope='Cache integrity and calculations only; not an independent on-chain economic truth label.')


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--report',type=Path,required=True); ap.add_argument('--raw-dir',type=Path,required=True)
    ap.add_argument('--output',type=Path,required=True); args=ap.parse_args()
    result=validate(json.loads(args.report.read_text()),args.raw_dir)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print('checks:',len(result['checks']),'passed:',result['passed'])
    if not result['passed']:
        for c in result['checks']:
            if not c['passed']: print(c)
        raise SystemExit(1)


if __name__=='__main__': main()
