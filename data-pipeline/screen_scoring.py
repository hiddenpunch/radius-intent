"""Grouped exploratory score; evidence gates cannot be replaced with points."""
import re
import math
import hashlib
import json
from copy import deepcopy

VERSION = 'grouped-score-v2'
ENTRYPOINTS = {
 '0x5ff137d4b0fdcd49dca30c7cf57e578a026d2789': 'v0.6',
 '0x0000000071727de22e5e9d8baf0edac6f37da032': 'v0.7',
 '0x4337084d9e255ff0702461cf8895ce9e3b5ff108': 'v0.8',
}
ENTRYPOINT_SOURCE = 'https://github.com/eth-infinitism/account-abstraction/releases'
GATES = {'successful_execution','distinct_markets','same_asset_quantity','complete_cash_flow',
         'net_profit','price_gap_source','alternatives'}
DEFAULT = dict(weights=dict(activity=1,concentration=1,alternating_trades=1), threshold=2)


def validated_episodes(review, address):
    if not review:
        return []
    if review.get('address','').lower()!=address.lower() or not review.get('reviewer') or not review.get('rationale'):
        raise ValueError('Episode review needs matching address, reviewer and rationale')
    accepted=[]
    for episode in review.get('episodes',[]):
        hashes=episode.get('tx_hashes',[])
        if not hashes or any(not re.fullmatch(r'0x[0-9a-fA-F]{64}',h) for h in hashes):
            raise ValueError('Episode review needs concrete transaction hashes')
        checks=episode.get('checks',{})
        if any(v not in (True,False,None) or (v is not None and type(v) is not bool) for v in checks.values()):
            raise ValueError('Evidence checks must be bool or null')
        evidence=episode.get('evidence',{})
        if all(checks.get(k) is True and isinstance(evidence.get(k),str) and evidence[k].strip() for k in GATES):
            accepted.append(episode)
    # Reviewer declarations are retained, but economic evidence has no independent
    # verifier yet. Fail closed: free text and booleans cannot certify arbitrage.
    return []


def score(result, review=None, config=None):
    config=config or DEFAULT
    f=result.get('flags',{}); rules=result.get('rules',{})
    inspection=result.get('inspection',{})
    daily=f.get('days_at_least_100',0)
    # Correlated frequency/repetition/time coverage share one capped bucket.
    activity=1.0 if daily>=2 or rules.get('allday',{}).get('hit') else 0.5 if f.get('high_frequency') else 0.0
    ep=(f.get('top_peer') or '').lower() in ENTRYPOINTS
    incomplete=inspection.get('trade_check',{}).get('status')=='insufficient_observation'
    components=dict(activity=activity,concentration=float(bool(f.get('one_contract_repeat')) and not ep),
                    alternating_trades=float(bool(rules.get('roundtrip',{}).get('hit')) and not incomplete))
    weights=config['weights']; threshold=config['threshold']
    if set(weights)!=set(components) or any(type(v) not in (int,float) or not math.isfinite(v) or v<=0 for v in weights.values()) or type(threshold) not in (int,float) or not math.isfinite(threshold) or threshold<=0:
        raise ValueError('Positive weights and threshold required')
    total=sum(components[k]*weights[k] for k in components)
    episodes=validated_episodes(review,result['address'])
    # Require independently referenced episodes, not repeated copies of one tx.
    independent=[]; used=set()
    for e in episodes:
        hashes={h.lower() for h in e['tx_hashes']}
        if not used.intersection(hashes): independent.append(e); used.update(hashes)
    if len(independent)>=2 and total>=threshold and not incomplete:
        level,label='arbitrage_strong','아비트라지 봇 정황 강함 (검토 근거 기반)'
    elif independent:
        level,label='arbitrage_episode','아비트라지 에피소드 근거 충족 · 봇 여부 보류'
    elif incomplete:
        level,label='pending_data','판정 보류 · 매도 관측 부족'
    elif total>=threshold:
        level,label='automation_suspect','자동화 의심'
    else:
        level,label='insufficient','근거 부족'
    return dict(version=VERSION,components=components,weights=weights,score=total,threshold=threshold,
                calibrated=False,level=level,label=label,independent_reviewed_episodes=len(independent),
                entrypoint_address_match=ep,entrypoint_source=ENTRYPOINT_SOURCE if ep else None,
                entrypoint_note='공식 주소 일치만 확인; 번들러 운영·바이트코드 인증 아님' if ep else None)


def apply(result, review=None, config=None):
    result['scoring']=score(result,review,config)
    result['episode_review'] = deepcopy(review)
    result['episode_review_sha256'] = hashlib.sha256(json.dumps(review,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    result['episode_review_status'] = 'pending_independent_evidence_verification' if review else 'not_submitted'
    result['arbitrage_status'] = 'unverified'
    s=result['scoring']; result['automation_signals']=s['components']; result['automation_score']=s['score']
    result['assessment']=s['label']; result['group']=s['level']
    return result
