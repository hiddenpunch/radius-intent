"""Compare grouped-score weights on reviewer-labelled train/validation splits; never invent labels.

라벨이 매우 적을 수 있으므로 학습 분할에서 고른 설정은 보류(검증) 분할에서 현재 설정보다 나을 때만 적용을 권하고,
아니면 현재 값(가중치 1, 기준점 2)을 유지한다(decide). 이력이 빈 주소는 점수를 매기지 않고 보류로 센다.
"""
import argparse, itertools, json, math, re
from collections import Counter
from pathlib import Path
from screen_scoring import score, DEFAULT

MIN_PER_CLASS = 5  # 보류 분할에 양성·음성이 각각 이만큼 있어야 새 설정 적용을 판단한다
TX = re.compile(r'0x[0-9a-fA-F]{64}')


def wilson(k, n, z=1.96):
    """Wilson 95% 구간 [하한, 상한]; n=0 이면 None."""
    if not n: return None
    p=k/n; d=1+z*z/n; c=(p+z*z/(2*n))/d; h=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/d
    return [round(max(0.0,c-h),4),round(min(1.0,c+h),4)]


def metrics(rows, config):
    tp=fp=tn=fn=abstain=positive_abstain=negative_abstain=0
    for r,label in rows:
        s=dict(level='pending_data') if r.get('records')==0 else score(r,config=config)  # 이력이 비면 보류
        if s['level']=='pending_data':
            abstain+=1
            positive_abstain+=int(label); negative_abstain+=int(not label)
            continue
        pred=s['score']>=config['threshold']
        if pred and label: tp+=1
        elif pred: fp+=1
        elif label: fn+=1
        else: tn+=1
    return dict(tp=tp,fp=fp,tn=tn,fn=fn,abstain=abstain,
                positive_abstain=positive_abstain,negative_abstain=negative_abstain,
                selective_recall=tp/(tp+fn) if tp+fn else None,
                selective_f1=2*tp/(2*tp+fp+fn) if 2*tp+fp+fn else 0,
                precision=tp/(tp+fp) if tp+fp else None,
                recall=tp/(tp+fn+positive_abstain) if tp+fn+positive_abstain else None,
                f1=2*tp/(2*tp+fp+fn+positive_abstain) if 2*tp+fp+fn+positive_abstain else 0,
                coverage=(tp+fp+tn+fn)/len(rows) if rows else 0,
                abstain_rate=abstain/len(rows) if rows else None,
                precision_ci=wilson(tp,tp+fp),recall_ci=wilson(tp,tp+fn+positive_abstain))


def decide(validation_current, validation_proposal, counts, proposal_config):
    """보류(검증) 분할 근거가 있을 때만 새 설정을 권한다. 아니면 현재 값을 유지한다."""
    pos,neg=counts['positive'],counts['negative']
    if pos<MIN_PER_CLASS or neg<MIN_PER_CLASS:
        short='·'.join(f'{name} {n}개' for name,n in (('양성',pos),('음성',neg)) if n<MIN_PER_CLASS)  # 실제로 모자란 쪽만 적는다
        return dict(apply=False,config=DEFAULT,reason=f'보류 분할의 {short}가 {MIN_PER_CLASS}개 미만이라 비교 근거가 부족함. 현재 값 유지')
    if proposal_config==DEFAULT:
        return dict(apply=False,config=DEFAULT,reason='학습 분할에서 고른 설정이 현재 값과 같음')
    better=validation_proposal['f1']>validation_current['f1'] and validation_proposal['fp']<=validation_current['fp']
    return dict(apply=better,config=proposal_config if better else DEFAULT,
                reason='보류 분할에서 F1 이 높고 오탐이 늘지 않음' if better else '보류 분할에서 현재 값보다 낫지 않음. 현재 값 유지')


def stage_counts(population, config, direct=None):
    """주소 결과에 설정을 적용했을 때 주소별 단계 {주소: 단계}. 이력이 빈 행은 그대로 판정 보류."""
    levels={r['address']:('pending_data' if 'scoring' not in r else score(r,r.get('episode_review'),config,direct)['level'])
            for r in population if r.get('group')!='error'}
    return levels


def evaluate(population, labels):
    by_address={r['address']:r for r in population}; split={'train':[],'validation':[]}; seen=set(); groups={}
    for row in labels:
        if row.get('automation_label') is None: continue
        a=row['address'].lower()
        if a in seen or a not in by_address: raise ValueError('Unknown or duplicate labelled address')
        if type(row['automation_label']) is not bool or row.get('split') not in split: raise ValueError('Boolean label and split required')
        if not row.get('reviewer') or not row.get('evidence_tx_hashes') or not row.get('rationale'): raise ValueError('Reviewer and evidence required')
        if any(not isinstance(h,str) or not TX.fullmatch(h) for h in row['evidence_tx_hashes']): raise ValueError('Evidence hashes must be 0x+64 hex')
        seen.add(a);split[row['split']].append((by_address[a],row['automation_label']))
        if row.get('group') is not None: groups.setdefault(row['group'],set()).add(row['split'])
    if any(len(v)>1 for v in groups.values()): raise ValueError('One operator group in both splits')
    if any({label for _,label in rows}!={True,False} for rows in split.values()):
        return dict(status='awaiting_reviewed_labels',calibrated=False,
                    counts={k:len(v) for k,v in split.items()},
                    reason='Both positive and negative automation labels required in disjoint train and validation sets; no automatic ground truth.')
    candidates=[]
    for weights in itertools.product((0.5,1,1.5),repeat=3):
        for threshold in (1.5,2,2.5,3):
            config=dict(weights=dict(zip(('activity','concentration','alternating_trades'),weights)),threshold=threshold)
            candidates.append(dict(config=config,train=metrics(split['train'],config)))
    best=max(candidates,key=lambda x:(x['train']['f1'],-x['train']['fp'],x['train']['coverage']))
    counts={k:dict(positive=sum(l for _,l in v),negative=sum(not l for _,l in v)) for k,v in split.items()}
    validation=metrics(split['validation'],best['config'])
    current=dict(config=DEFAULT,train=metrics(split['train'],DEFAULT),validation=metrics(split['validation'],DEFAULT))
    return dict(status='evaluated_proposal',calibrated=False,auto_applied=False,selected_on='train_only',
                proposal=best,validation=validation,candidates=candidates,current=current,label_counts=counts,
                ties=sum(c['train']['f1']==best['train']['f1'] and c['train']['fp']==best['train']['fp'] for c in candidates),
                decision=decide(current['validation'],validation,counts['validation'],best['config']),
                note='Automation evaluation only. Reviewer labels and sample size must be assessed before adopting weights. The threshold also gates arbitrage_strong, so a new config can move addresses between arbitrage stages (see stages).')


def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--report',type=Path,required=True)
    ap.add_argument('--labels',type=Path,required=True);ap.add_argument('--output',type=Path,required=True)
    ap.add_argument('--stage-report',type=Path,help='단계 변화를 볼 review_report.json (예: deliverables-v8-direct)')
    ap.add_argument('--direct-evidence',type=Path,help='그 보고서를 만들 때 쓴 direct_evidence.py results.json')
    args=ap.parse_args()
    if bool(args.stage_report)!=bool(args.direct_evidence):  # 직접 근거 없이 단계를 다시 세면 아비트라지 단계가 사라진다
        ap.error('--stage-report 와 --direct-evidence 는 함께 줘야 함')
    r=json.loads(args.report.read_text());population=r.get('population',r.get('results',[]))
    if not args.labels.exists():
        args.labels.write_text(json.dumps([dict(address=x['address'],automation_label=None,split=None,
            reviewer=None,evidence_tx_hashes=[],rationale=None) for x in population],ensure_ascii=False,indent=2))
    result=evaluate(population,json.loads(args.labels.read_text()))
    if args.stage_report and result['status']=='evaluated_proposal':
        stage_pop=json.loads(args.stage_report.read_text())['population']
        direct=json.loads(args.direct_evidence.read_text())
        now=stage_counts(stage_pop,DEFAULT,direct); new=stage_counts(stage_pop,result['proposal']['config'],direct)
        reported=Counter(x['group'] for x in stage_pop if x.get('group')!='error')
        if Counter(now.values())!=reported:  # 현재 값으로 다시 센 단계가 보고서와 다르면 비교 자체가 틀린다
            raise SystemExit(f'current stages {dict(Counter(now.values()))} != report {dict(reported)}; wrong --direct-evidence?')
        result['stages']=dict(report_counts=dict(Counter(x['group'] for x in stage_pop)),current=dict(Counter(now.values())),
                              proposal=dict(Counter(new.values())),applied=dict(Counter((now if result['decision']['config']==DEFAULT else new).values())),
                              transitions={f'{a}->{b}':n for (a,b),n in sorted(Counter((now[x],new[x]) for x in now if now[x]!=new[x]).items())})
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2));print(result['status'])


if __name__=='__main__':main()
