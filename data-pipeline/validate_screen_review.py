"""Offline verification of selected report provenance, calculations and evidence coverage.

검사 묶음 (중간보고서 7.6 이 남긴 허점 보완 포함):
- 빈 보고서·필수 해시 누락이면 실패 (nonempty:*, required_hash:*)
- 원문 캐시와 manifest 의 수집 범위(종료 블록)가 다르면 실패 (manifest:*, cache_range:*)
- 서로 다른 종료 블록·서로 다른 직접 근거 문서가 섞이거나, 직접 근거 문서가 manifest 보다 뒤 시점이면 실패 (snapshot:*)
- 주소 행이 겹치거나, 대표 사례가 같은 주소의 주소 행과 다르거나, 표시 단계가 scoring 과 다르면 실패
  (population:*, selected:*, scoring:*)
- 직접 근거를 쓴 보고서는 그 결과 문서 없이 통과하지 않는다 (direct:*). 청산 판정기 결과도 같다 (liquidation:*)
- 이력이 빈 주소는 판정 보류여야 한다 (empty_history_pending)
- 근거 거래 해시는 0x+64 hex 여야 한다 (hash_format)
"""
import argparse
import hashlib
import json
import math
import re
from pathlib import Path
import screen_addresses as sa
from audit_screen_gains import assess

# build_screen_report.assemble 이 code_sha256 에 적는 파일. 하나라도 빠지면 어떤 코드로 만든 결과인지 모른다.
REQUIRED_CODE = ('data-pipeline/screen_addresses.py', 'data-pipeline/build_screen_report.py', 'data-pipeline/screen_checks.py',
                 'data-pipeline/screen_scoring.py', 'data-pipeline/screen_flows.py', 'data-pipeline/audit_screen_gains.py',
                 'llm-baseline/build_packs.py', 'llm-baseline/run_rules.js', 'mockup-data/rules.js')
SHA = re.compile(r'[0-9a-f]{64}')
TX = re.compile(r'0x[0-9a-fA-F]{64}')


def is_sha(v): return isinstance(v, str) and SHA.fullmatch(v) is not None
def is_tx(v): return isinstance(v, str) and TX.fullmatch(v) is not None


def direct_digest(direct):
    """screen_scoring.apply 가 주소 행에 적는 직접 근거 문서 해시와 같은 방식."""
    return hashlib.sha256(json.dumps(direct, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def validate(report, raw_dir, direct=None, liquidation=None):
    checks=[]
    def check(name, passed, address=None): checks.append(dict(check=name,passed=bool(passed),address=address))
    population=report.get('population') or []; selected=report.get('selected') or []
    check('nonempty:population',len(population)>0); check('nonempty:selected',len(selected)>0)
    code=report.get('code_sha256') or {}
    for file in REQUIRED_CODE:
        check('required_hash:code_sha256:'+file,is_sha(code.get(file)))
    for file, expected in code.items():
        check('code_sha256:'+file,hashlib.sha256((sa.ROOT/file).read_bytes()).hexdigest()==expected)
    check('required_hash:reference_sha256',is_sha(report.get('reference_sha256')))
    live=[r for r in population if r.get('group')!='error']
    # 주소 행이 겹치면 단계별 개수가 부풀어도 모른다. 대표 사례는 같은 주소의 주소 행과 같아야 하고,
    # 표시용 단계·문구·점수(group·assessment·automation_score)는 scoring 에서 나온 값이어야 한다.
    check('population:unique_addresses',len({r.get('address') for r in population})==len(population))
    by_address={r.get('address'):r for r in population}
    check('selected:matches_population',all(case.get('current')==by_address.get((case.get('current') or {}).get('address')) for case in selected))
    check('scoring:display_fields',all(r['group']==r['scoring'].get('level') and r.get('assessment')==r['scoring'].get('label')
                                       and r.get('automation_score')==r['scoring'].get('score') for r in live if 'scoring' in r))
    check('required_hash:population_source_sha256',all(is_sha(r.get('source_sha256')) for r in live if r.get('records')))
    # manifest: 원문 캐시를 받은 범위. 보고서에 적힌 범위와 폴더의 manifest 가 같아야 한다.
    manifest_path=raw_dir.parent/'collection_manifest.json'
    manifest=json.loads(manifest_path.read_text()) if manifest_path.exists() else None
    check('manifest:present',manifest is not None and manifest.get('to_block'))
    check('manifest:matches_report',manifest is not None and manifest==report.get('collection'))
    end=int(manifest['to_block'],16) if manifest and manifest.get('to_block') else None
    # 같은 시점: 300개 행의 종료 블록이 manifest 와 같고, 직접 근거 문서가 하나뿐이어야 한다.
    check('snapshot:population_to_block',end is not None and all(int(r['to_block'],16)==end for r in live if r.get('to_block')))
    check('snapshot:population_to_block_recorded',all(r.get('to_block') or not r.get('records') for r in live))
    docs={(r['direct_evidence'].get('verifier'),r['direct_evidence'].get('sha256')) for r in live if r.get('direct_evidence')}
    check('snapshot:one_direct_document',len(docs)<=1 and (not docs or all(r.get('direct_evidence') for r in live if 'scoring' in r)))
    if docs or direct is not None:
        check('direct:document_supplied',direct is not None)
        check('direct:digest_matches',direct is not None and docs=={(direct.get('verifier'),direct_digest(direct))})
        if direct is not None:
            dend=direct.get('to_block')
            check('snapshot:direct_within_to_block',isinstance(dend,int) and all(e.get('block_number',dend+1)<=dend for e in direct.get('episodes',[])))
            # 직접 근거 문서는 주소 수집(manifest)보다 같거나 앞선 시점이어야 한다. 뒤면 수집 뒤의 거래(미래 정보)가 판정에 들어간다.
            # 실제: 직접 근거 v2 53,182,362 < 300개 수집 53,200,187 (시점이 다르고, 앞선 쪽만 허용)
            check('snapshot:direct_not_after_manifest',end is not None and isinstance(dend,int) and dend<=end
                  and all(isinstance(e.get('block_number'),int) and e['block_number']<=end for e in direct.get('episodes',[])))
    # 청산 판정기(liquidation.py)를 켠 보고서: 행에 적힌 청산 결과 문서가 하나이고, 받은 문서와 해시가 같아야 한다.
    ldocs={(r['liquidation'].get('version'),r['liquidation'].get('sha256')) for r in live if r.get('liquidation')}
    if ldocs or liquidation is not None:
        check('liquidation:document_supplied',liquidation is not None)
        check('liquidation:digest_matches',liquidation is not None and ldocs=={(liquidation.get('version'),direct_digest(liquidation))})
    check('empty_history_pending',all(r.get('group')=='pending_data' for r in live if r.get('records')==0))
    check('hash_format:population_validated',all(is_tx(h) for r in live for h in (r.get('direct_evidence') or {}).get('validated_tx_hashes',[])))
    from screen_flows import investigate
    from screen_scoring import score
    for case in selected:
        r=case['current']; a=r['address']; path=raw_dir/f'{a}.json'
        if not path.exists():
            check('cache_present',False,a); continue
        raw=json.loads(path.read_text())
        check('required_hash:source_sha256',is_sha(r.get('source_sha256')),a)
        check('required_hash:episode_review_sha256',is_sha(r.get('episode_review_sha256')),a)
        check('source_sha256',hashlib.sha256(path.read_bytes()).hexdigest()==r.get('source_sha256'),a)
        blocks=[int(t['blockNum'],16) for side in ('out','in') for t in raw.get(side,[])]
        blocks+=[e['block_number'] for e in raw.get('eth_back_evidence',{}).values() if e.get('block_number') is not None]
        check('cache_range:to_block_matches_manifest',end is not None and raw.get('to_block') is not None and int(raw['to_block'],16)==end,a)
        check('cache_range:blocks_within_manifest',end is not None and all(b<=end for b in blocks),a)
        check('snapshot:selected_to_block',end is not None and r.get('to_block') is not None and int(r['to_block'],16)==end,a)
        review=r.get('episode_review') or {}
        hashes=[h for e in review.get('episodes',[]) for h in e.get('tx_hashes',[])]
        hashes+=(r.get('direct_evidence') or {}).get('validated_tx_hashes',[])
        hashes+=[x['tx_hash'] for x in r.get('gain_audit',[])]+list(raw.get('eth_back_evidence',{}))
        check('hash_format',all(is_tx(h) for h in hashes),a)
        now=sa.screen(a,raw)
        for key in ('outgoing','flags','rules','eth_back_coverage','outgoing_by_hour_kst'):
            check('reproduce:'+key,now[key]==r[key],a)
        check('reproduce:fund_flow', investigate(raw,path)==r.get('fund_flow'),a)
        try:  # 형식이 틀린 검토 입력·직접 근거 문서는 score 가 거부한다 -> 멈추지 않고 실패로 기록
            scored=score(now,r.get('episode_review'),direct=direct,liquidation=liquidation)
        except ValueError:
            scored=None
        check('reproduce:scoring', scored==r['scoring'],a)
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
            source=Path(audit['source_file'])  # 저장소 밖 상대 경로: 현재 폴더 또는 원문 폴더의 상위에서 찾는다
            source=next((b/source for b in (Path.cwd(),*raw_dir.resolve().parents) if (b/source).exists()),source)
            check('gain_source_sha256:'+audit['tx_hash'],hashlib.sha256(source.read_bytes()).hexdigest()==audit['source_sha256'],a)
            check('gain_audit:'+audit['tx_hash'],assess(json.loads(source.read_text()),a)==audit['assessment'],a)
        check('no_truth_promotion',r['ground_truth_label'] is None and r['arbitrage_status']=='unverified',a)
    return dict(passed=all(c['passed'] for c in checks),checks=checks,
                scope='Cache integrity and calculations only; not an independent on-chain economic truth label.')


def main():
    ap=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--report',type=Path,required=True); ap.add_argument('--raw-dir',type=Path,required=True)
    ap.add_argument('--direct-evidence',type=Path,help='보고서를 만들 때 쓴 direct_evidence.py results.json (보고서가 직접 근거를 쓰면 필수)')
    ap.add_argument('--liquidation',type=Path,help='보고서를 만들 때 쓴 liquidation.py results.json (보고서가 청산 판정기를 쓰면 필수)')
    ap.add_argument('--output',type=Path,required=True); args=ap.parse_args()
    direct=json.loads(args.direct_evidence.read_text()) if args.direct_evidence else None
    liquidation=json.loads(args.liquidation.read_text()) if args.liquidation else None
    result=validate(json.loads(args.report.read_text()),args.raw_dir,direct,liquidation)
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2))
    print('checks:',len(result['checks']),'passed:',result['passed'])
    if not result['passed']:
        for c in result['checks']:
            if not c['passed']: print(c)
        raise SystemExit(1)


if __name__=='__main__': main()
