import csv, json
from pathlib import Path
from collections import defaultdict, Counter

PROJECT = Path(r"C:\OpenCodeInf\Projetos\Catherine_Patch")
WORK = Path(r"G:\Catherine_Patch_work")
REPORT = WORK / "report"

rows=list(csv.DictReader(open(REPORT/'apply_plan.csv','r',encoding='utf-8')))
by_target=defaultdict(list)
for r in rows:
    by_target[(r['cpk'],r['target'].lower())].append(r)

def src_priority(src, target, rule):
    s=src.replace('\\','/').lower()
    t=target.replace('\\','/').lower()
    p=0
    if rule == 'exact': p += 100
    t_lang = None
    for lang in ['_s/','_f/','_g/','_i/','_e/']:
        if lang in '/'+t+'/': t_lang = lang[1]; break
    s_lang = None
    for lang in ['_s/','_f/','_g/','_i/','_e/']:
        if lang in '/'+s+'/': s_lang = lang[1]; break
    if t_lang and s_lang and t_lang==s_lang: p += 60
    if s_lang == 'e': p += 20
    if t_lang == 's' and s_lang == 's': p += 60
    if t_lang == 'f' and s_lang == 'f': p += 60
    if t_lang == 'g' and s_lang == 'g': p += 60
    if t_lang == 'i' and s_lang == 'i': p += 60
    if rule.startswith('approved_vs_default'): p += 40
    if rule.startswith('approved_stagename_primary'): p += 40
    # prefer explicit same-language source folder match by name
    return p

resolved=[]
conflict_notes=[]
for (cpk,tgt_l), rs in by_target.items():
    if len(rs)==1:
        resolved.append(rs[0])
        continue
    scored=[(src_priority(r['src'], r['target'], r['rule']), i, r) for i,r in enumerate(rs)]
    scored.sort(key=lambda x:(-x[0], x[1]))
    best=scored[0][2]
    resolved.append(best)
    conflict_notes.append({
        'cpk':cpk,'target':best['target'],
        'chosen_src':best['src'],'chosen_rule':best['rule'],
        'discarded':[{'src':r['src'],'rule':r['rule']} for _,_,r in scored[1:]]
    })

with open(REPORT/'apply_plan_resolved.csv','w',newline='',encoding='utf-8') as f:
    w=csv.DictWriter(f, fieldnames=['src','cpk','target','rule'])
    w.writeheader(); w.writerows(resolved)
with open(REPORT/'conflicts_resolved.json','w',encoding='utf-8') as f:
    json.dump(conflict_notes,f,ensure_ascii=False,indent=2)

print('resolved_count=',len(resolved))
print('conflicts=',len(conflict_notes))
cats=Counter()
for c in conflict_notes:
    t=c['target'].lower()
    if 'kfmiddlefloor' in t: cats['kfmiddlefloor']+=1
    elif 'stagename_s/' in t: cats['stagename_S']+=1
    elif '/panel/' in t: cats['panel']+=1
    else: cats['other']+=1
print('conflict_cats=',dict(cats))
for c in conflict_notes[:10]:
    print(' KEEP',c['chosen_src'],'=>',c['cpk']+':'+c['target'],'RULE',c['chosen_rule'])
    for d in c['discarded'][:2]:
        print('   DROP',d['src'],'RULE',d['rule'])
