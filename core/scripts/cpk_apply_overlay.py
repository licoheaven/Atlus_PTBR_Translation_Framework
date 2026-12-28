import csv, shutil, os, json
from pathlib import Path
from collections import Counter

PROJECT = Path(r"C:\OpenCodeInf\Projetos\Catherine_Patch")
WORK = Path(r"G:\Catherine_Patch_work")
PATCH_SRC = PROJECT / "output_patch"
ORIG = WORK / "orig"
OUT = WORK / "out"
REPORT = WORK / "report"
REPORT.mkdir(parents=True, exist_ok=True)

rows = list(csv.DictReader(open(REPORT / 'apply_plan_resolved.csv', 'r', encoding='utf-8')))
skipped = list(csv.DictReader(open(REPORT / 'skipped_plan.csv', 'r', encoding='utf-8')))

# 1) copy orig -> out (full trees)
for name in ('base', 'keyfree', 'puzzle'):
    src = ORIG / f"{name}_orig"
    dst = OUT / f"{name}_out"
    if dst.exists():
        shutil.rmtree(dst)
    print('copying', name, '...')
    shutil.copytree(src, dst)
    n = sum(1 for _ in dst.rglob('*') if _.is_file())
    print(' copied', name, n)

# 2) overlay
copied = 0
missing_src = []
over_by_cpk = Counter()
for r in rows:
    src = PATCH_SRC / r['src']
    dst = OUT / f"{r['cpk']}_out" / Path(r['target'])
    if not src.exists():
        missing_src.append(r['src'])
        continue
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    copied += 1
    over_by_cpk[r['cpk']] += 1

print('overlay_copied=', copied)
print('overlay_by_cpk=', dict(over_by_cpk))
print('missing_src=', len(missing_src))
for m in missing_src[:10]:
    print(' MISSING_SRC', m)

# 3) verify out counts
for name in ('base', 'keyfree', 'puzzle'):
    dst = OUT / f"{name}_out"
    n = sum(1 for _ in dst.rglob('*') if _.is_file())
    print('out', name, n)

# 4) skipped report
with open(REPORT / 'skipped_report.txt', 'w', encoding='utf-8') as f:
    f.write('SKIPPED REPORT (not applied)\n')
    f.write(f'total_skipped_rows={len(skipped)}\n\n')
    for r in skipped:
        f.write(f"{r['reason']}\t{r['src']}\n")

# blocked ext files
mapping = list(csv.DictReader(open(PROJECT / 'work/merge_report/mapping.csv', 'r', encoding='utf-8')))
blocked = [r['src'] for r in mapping if r['status'] == 'blocked_ext']
with open(REPORT / 'blocked_ext_report.txt', 'w', encoding='utf-8') as f:
    f.write(f'BLOCKED_EXT (not copied, heavy/forbidden): {len(blocked)}\n')
    for s in blocked:
        f.write(s + '\n')

print('skipped_report_written=', str(REPORT / 'skipped_report.txt'))
print('blocked_report_written=', str(REPORT / 'blocked_ext_report.txt'))
