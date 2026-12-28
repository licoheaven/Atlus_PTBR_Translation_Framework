import csv, json, re
from pathlib import Path
from collections import Counter

PROJECT = Path(r"C:\OpenCodeInf\Projetos\Catherine_Patch")
WORK = Path(r"G:\Catherine_Patch_work")
PATCH_SRC = PROJECT / "output_patch"
ORIG = WORK / "orig"
REPORT = WORK / "report"
REPORT.mkdir(parents=True, exist_ok=True)

mapping_csv = PROJECT / "work" / "merge_report" / "mapping.csv"
rows = list(csv.DictReader(open(mapping_csv, 'r', encoding='utf-8')))

skipped = []
applied = []  # (src_rel, cpk, target_rel, rule)

# index existing targets in orig for safety
orig_index = {}
for name in ('base','keyfree','puzzle'):
    basep = ORIG / f"{name}_orig"
    s = set()
    for p in basep.rglob('*'):
        if p.is_file():
            s.add(p.relative_to(basep).as_posix().lower())
    orig_index[name]=s
    print('orig_index', name, len(s))

def exists_in_orig(cpk, target_rel):
    return target_rel.replace('\\','/').lower() in orig_index[cpk]

def re_sub_lang(p):
    # normalize lang segments like _E/_F/_G/_I/_S in folder names
    return re.sub(r'(_[EFGIS])(?=/|$)', '_L', p, flags=re.IGNORECASE)

matched_rows = [r for r in rows if r['status'] in ('matched','matched_multi')]
ambiguous_rows = [r for r in rows if r['status'] == 'ambiguous']

# handle matched/matched_multi
for r in matched_rows:
    src = r['src']
    targets_str = r['targets']
    if not targets_str:
        skipped.append((src,'empty_targets'))
        continue
    tlist = []
    for part in targets_str.split(' | '):
        p1 = part.split(':',1)
        if len(p1) < 2:
            continue
        cpk = p1[0]
        rest = p1[1]
        p2 = rest.rsplit(':',1)
        if len(p2) < 2:
            target, rule = rest, ''
        else:
            target, rule = p2[0], p2[1]
        tlist.append((cpk,target,rule))

    chosen = []
    for cpk,target,rule in tlist:
        # per rule: do not duplicate into base:test/kato/*
        if target.lower().startswith('test/kato/'):
            skipped.append((src, f'skip_test_kato_target:{target}'))
            continue
        if cpk not in orig_index or not exists_in_orig(cpk, target):
            skipped.append((src, f'target_not_in_orig:{cpk}:{target}'))
            continue
        chosen.append((cpk,target,rule))
    if not chosen:
        if not any(x[0]==src for x in skipped):
            skipped.append((src,'no_valid_target'))
        continue
    for cpk,target,rule in chosen:
        applied.append((src,cpk,target,rule))

# handle ambiguous per approved rules
for r in ambiguous_rows:
    src = r['src']
    s = src.replace('\\','/').lower()
    targets_str = r['targets']
    tlist = []
    for part in targets_str.split(' | '):
        p1 = part.split(':',1)
        if len(p1) < 2: continue
        cpk = p1[0]
        rest = p1[1]
        p2 = rest.rsplit(':',1)
        target, rule = (p2[0], p2[1]) if len(p2)==2 else (rest,'')
        tlist.append((cpk,target,rule))

    chosen = []
    if s.startswith('puzzle/panel/'):
        # only puzzle:puzzle/panel/* (do NOT duplicate in base:test/kato/*)
        for cpk,target,rule in tlist:
            if cpk=='puzzle' and target.lower().startswith('puzzle/panel/'):
                if exists_in_orig(cpk,target):
                    chosen.append((cpk,target,'approved_panel_puzzle_only'))
        if not chosen:
            for cpk,target,rule in tlist:
                if cpk=='puzzle' and '/panel/' in target.lower() and not target.lower().startswith('test/kato/'):
                    if exists_in_orig(cpk,target):
                        chosen.append((cpk,target,'approved_panel_puzzle_only_fallback'))
    elif s.startswith('puzzle/stagename_e/'):
        # -> puzzle:puzzle/stagename/* (and variant S if exists in EU; not touch base:test/kato/*)
        base_name = Path(src).name
        primary = f"puzzle/stagename/{base_name}"
        if exists_in_orig('puzzle', primary):
            chosen.append(('puzzle', primary, 'approved_stagename_primary'))
        s_variant = f"puzzle/stagename_S/{base_name}"
        if exists_in_orig('puzzle', s_variant):
            chosen.append(('puzzle', s_variant, 'approved_stagename_S'))
        if not chosen:
            for pref in ('puzzle/stagename/','puzzle/stagename_s/'):
                for cpk,target,rule in tlist:
                    if cpk=='puzzle' and target.lower().startswith(pref) and exists_in_orig(cpk,target):
                        chosen.append((cpk,target,'approved_stagename_fallback'))
            if not chosen:
                for cpk,target,rule in tlist:
                    if cpk=='puzzle' and not target.lower().startswith('test/kato/') and exists_in_orig(cpk,target):
                        chosen.append((cpk,target,'approved_stagename_fallback2'))
                        break
    elif s.startswith('vs/e/'):
        # remaining -> prioritize same CPK/context without duplicating in base:test/kato/*
        base_name = Path(src).name
        default_target = f"vs/{base_name}"
        if exists_in_orig('base', default_target):
            chosen.append(('base', default_target, 'approved_vs_default_context'))
        else:
            for cpk,target,rule in tlist:
                if cpk=='base' and target.lower().startswith('vs/') and not target.lower().startswith('test/kato/') and exists_in_orig(cpk,target):
                    chosen.append((cpk,target,'approved_vs_fallback'))
                    break
    else:
        # generic remaining: prioritize same CPK/context, no test/kato
        src_parent = str(Path(src).parent).replace('\\','/').lower()
        best = None
        for cpk,target,rule in tlist:
            if target.lower().startswith('test/kato/'):
                continue
            if cpk not in orig_index or not exists_in_orig(cpk,target):
                continue
            tp = str(Path(target).parent).replace('\\','/').lower()
            score = 0
            if tp == src_parent: score += 10
            src_parent_norm = re_sub_lang(src_parent)
            tp_norm = re_sub_lang(tp)
            if tp_norm == src_parent_norm: score += 8
            if score > 0 and (best is None or score > best[0]):
                best = (score, cpk,target,rule)
        if best:
            chosen.append((best[1],best[2],'approved_context_match'))
        else:
            for cpk,target,rule in tlist:
                if target.lower().startswith('test/kato/'): continue
                if cpk in orig_index and exists_in_orig(cpk,target):
                    chosen.append((cpk,target,'approved_first_non_testkato'))
                    break

    if not chosen:
        skipped.append((src,'ambiguous_unresolved_by_rules'))
    else:
        for cpk,target,rule in chosen:
            applied.append((src,cpk,target,rule))

# handle orphans/disallowed explicitly as skipped
for r in rows:
    if r['status'] == 'orphan':
        skipped.append((r['src'], 'orphan_no_target'))
    elif r['status'] == 'disallowed_ext':
        skipped.append((r['src'], f"disallowed_ext:{Path(r['src']).suffix.lower()}"))

# de-dup applied by (src,cpk,target)
seen=set()
applied2=[]
for a in applied:
    k=(a[0].lower(),a[1],a[2].lower())
    if k in seen: continue
    seen.add(k)
    applied2.append(a)
applied=applied2

by_cpk = Counter(a[1] for a in applied)
by_rule = Counter(a[3] for a in applied)
print('APPLIED_COUNT=',len(applied))
print('BY_CPK=', dict(by_cpk))
print('SKIPPED_COUNT=',len(skipped))
print('SKIPPED_RULES=', dict(Counter(s[1].split(':')[0] for s in skipped).most_common()))

with open(REPORT/'apply_plan.csv','w',newline='',encoding='utf-8') as f:
    w=csv.writer(f); w.writerow(['src','cpk','target','rule'])
    for a in applied: w.writerow(a)
with open(REPORT/'skipped_plan.csv','w',newline='',encoding='utf-8') as f:
    w=csv.writer(f); w.writerow(['src','reason'])
    for s in skipped: w.writerow(s)

amb_res = [(s,cpk,tgt,rule) for s,cpk,tgt,rule in applied if rule.startswith('approved_')]
print('AMB_RESOLVED_COUNT=',len(amb_res))
for s,cpk,tgt,rule in amb_res[:15]:
    print(' RES', rule, '|', s, '->', cpk+':'+tgt)
for s,cpk,tgt,rule in amb_res[-10:]:
    print(' RES_TAIL', rule, '|', s, '->', cpk+':'+tgt)

unres=[s for s in skipped if s[1]=='ambiguous_unresolved_by_rules']
print('UNRESOLVED_AMBIG=',len(unres))
for s in unres[:10]: print(' UNRES',s[0])
