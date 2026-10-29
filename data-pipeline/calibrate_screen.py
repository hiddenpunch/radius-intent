"""Compare grouped-score weights on reviewer-labelled train/validation splits; never invent labels."""
import argparse, itertools, json
from pathlib import Path
from screen_scoring import score


def metrics(rows, config):
    tp=fp=tn=fn=abstain=positive_abstain=negative_abstain=0
    for r,label in rows:
        s=score(r,config=config)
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
                coverage=(tp+fp+tn+fn)/len(rows) if rows else 0)


def evaluate(population, labels):
    by_address={r['address']:r for r in population}; split={'train':[],'validation':[]}; seen=set()
    for row in labels:
        if row.get('automation_label') is None: continue
        a=row['address'].lower()
        if a in seen or a not in by_address: raise ValueError('Unknown or duplicate labelled address')
        if type(row['automation_label']) is not bool or row.get('split') not in split: raise ValueError('Boolean label and split required')
        if not row.get('reviewer') or not row.get('evidence_tx_hashes') or not row.get('rationale'): raise ValueError('Reviewer and evidence required')
        seen.add(a);split[row['split']].append((by_address[a],row['automation_label']))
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
    return dict(status='evaluated_proposal',calibrated=False,auto_applied=False,selected_on='train_only',
                proposal=best,validation=metrics(split['validation'],best['config']),candidates=candidates,
                note='Automation evaluation only. Reviewer labels and sample size must be assessed before adopting weights; arbitrage gates unchanged.')


def main():
    ap=argparse.ArgumentParser(description=__doc__);ap.add_argument('--report',type=Path,required=True)
    ap.add_argument('--labels',type=Path,required=True);ap.add_argument('--output',type=Path,required=True)
    args=ap.parse_args();r=json.loads(args.report.read_text());population=r.get('population',r.get('results',[]))
    if not args.labels.exists():
        args.labels.write_text(json.dumps([dict(address=x['address'],automation_label=None,split=None,
            reviewer=None,evidence_tx_hashes=[],rationale=None) for x in population],ensure_ascii=False,indent=2))
    result=evaluate(population,json.loads(args.labels.read_text()))
    args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2));print(result['status'])


if __name__=='__main__':main()
