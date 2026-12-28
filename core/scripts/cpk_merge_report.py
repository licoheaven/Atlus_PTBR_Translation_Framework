import json
import re
import subprocess
from pathlib import Path
from collections import Counter
import csv

PROJECT_ROOT = Path(r"C:\OpenCodeInf\Projetos\Catherine_Patch")
DATA_DIR = PROJECT_ROOT / r"ps4_clean_base\Image0\data"
PATCH_SRC = PROJECT_ROOT / "output_patch"
WORK_DIR = PROJECT_ROOT / "work"
REPORT_DIR = WORK_DIR / "merge_report"

CRIFS_CLI = PROJECT_ROOT / r"tools\CriFsV2Lib.Cli\CriFsCli.exe"
CPK_MAKEC = PROJECT_ROOT / r"tools\_dl\crifstools_2_40_13\cpkmakec.exe"

CPK_FILES = {
    "base": DATA_DIR / "Base.cpk",
    "keyfree": DATA_DIR / "Keyfree.cpk",
    "puzzle": DATA_DIR / "Puzzle.cpk",
}

ALLOWED_EXTS = {
    ".bmd", ".bf", ".fnt", ".ttf",
    ".spd", ".dds", ".pac",
    ".bin", ".dat", ".evs", ".evt", ".pbd",
}
BLOCKED_EXTS = {".gfs", ".gmd", ".map", ".apk", ".rty"}


def norm_rel(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def norm_key(s: str) -> str:
    return s.replace("\\", "/").lower()


def list_cpk(cpk_path: Path):
    r = subprocess.run([str(CRIFS_CLI), "list", str(cpk_path)], capture_output=True, text=True, encoding="utf-8", errors="ignore")
    lines = []
    for line in (r.stdout or "").splitlines():
        line = line.strip()
        if not line or line.startswith("TOTAL:"):
            continue
        lines.append(line.replace("\\", "/"))
    return lines


def index_orig():
    # Use CPK listings (reliable). Avoid CriFsCli extract on Layla-packed originals.
    idx = {}
    for name, cpk_path in CPK_FILES.items():
        files = {}
        if cpk_path.exists():
            for p in list_cpk(cpk_path):
                files[norm_key(p)] = p
        idx[name] = files
    return idx


def candidates(rel: str):
    out = [("exact", rel)]
    no_e = "/".join(re.sub(r"^e_", "", seg, flags=re.IGNORECASE) for seg in rel.split("/"))
    if norm_key(no_e) != norm_key(rel):
        out.append(("strip_e_", no_e))
    low = rel.lower()
    if low.startswith("event_e/"):
        ev = "event/" + rel[len("event_e/"):]
        out.append(("event_e_to_event", ev))
        ev_no_e = "/".join(re.sub(r"^e_", "", seg, flags=re.IGNORECASE) for seg in ev.split("/"))
        if norm_key(ev_no_e) != norm_key(ev):
            out.append(("event_e+strip_e_", ev_no_e))
    # puzzle/script_E/F/G/I/S -> puzzle/script
    m = re.match(r"^(puzzle/script)_[EFGIS]/(.+)$", rel, flags=re.IGNORECASE)
    if m:
        out.append(("puzzle_script_lang", m.group(1) + "/" + m.group(2)))
    # kfmiddlefloor_E -> kfmiddlefloor_S/F/G/I (PS4 EU has no E)
    m2 = re.match(r"^kfmiddlefloor_E/(.+)$", rel, flags=re.IGNORECASE)
    if m2:
        for lang in ["S", "F", "G", "I"]:
            out.append((f"kfmiddlefloor_E_to_{lang}", f"kfmiddlefloor_{lang}/{m2.group(1)}"))
    # keyfree/kfsprite/E/* -> keyfree/kfsprite/*
    m3 = re.match(r"^keyfree/kfsprite/E/(.+)$", rel, flags=re.IGNORECASE)
    if m3:
        out.append(("kfsprite_E_to_base", f"keyfree/kfsprite/{m3.group(1)}"))
    return out


def resolve_match(rel, idx):
    matches = []
    seen = set()
    for rule, cand in candidates(rel):
        ck = norm_key(cand)
        for name in ("base", "keyfree", "puzzle"):
            if ck in idx[name]:
                tgt = idx[name][ck]
                key = (name, norm_key(tgt))
                if key not in seen:
                    seen.add(key)
                    matches.append((name, tgt, rule))

    if not matches:
        bn = Path(rel).name.lower()
        bn_matches = []
        for name in ("base", "keyfree", "puzzle"):
            for k, v in idx[name].items():
                if k == bn or k.endswith('/' + bn):
                    bn_matches.append((name, v))
        if len(bn_matches) == 1:
            matches.append((bn_matches[0][0], bn_matches[0][1], "basename_unique"))
        elif len(bn_matches) > 1:
            parent = str(Path(rel).parent).replace("\\", "/").lower()
            parent_tail = parent.split('/')[-1] if parent not in ('', '.') else ''
            scored = []
            for name, v in bn_matches:
                vp = str(Path(v).parent).replace("\\", "/").lower()
                score = 0
                if vp == parent:
                    score += 10
                if parent_tail and parent_tail in vp:
                    score += 3
                if parent.startswith('event_e') and vp.startswith('event/'):
                    score += 5
                if 'kfmiddlefloor_e' in parent and 'kfmiddlefloor_' in vp:
                    score += 4
                if parent.startswith('puzzle/script_') and vp == 'puzzle/script':
                    score += 6
                if 'kfsprite/e' in parent and vp == 'keyfree/kfsprite':
                    score += 4
                # prefer same language-ish folder
                for lang in ['e','f','g','i','s']:
                    if f'_{lang}/' in ('/' + parent + '/') and f'_{lang}/' in ('/' + vp + '/'):
                        score += 2
                scored.append((score, name, v))
            scored.sort(key=lambda x: (-x[0], x[1], x[2].lower()))
            best_score = scored[0][0]
            best = [(n, v) for s, n, v in scored if s == best_score and s > 0]
            if len(best) == 1:
                matches.append((best[0][0], best[0][1], "basename_scored"))
            elif len(best) > 1:
                return {"status": "ambiguous", "matches": [(n, v, "basename_ambiguous_tie") for n, v in best[:8]]}
            else:
                return {"status": "ambiguous", "matches": [(n, v, "basename_ambiguous") for n, v in bn_matches[:8]]}

    if not matches:
        return {"status": "orphan", "matches": []}

    uniq = {}
    for name, tgt, rule in matches:
        uniq.setdefault((name, norm_key(tgt)), (name, tgt, rule))
    matches = list(uniq.values())
    if len(matches) == 1:
        return {"status": "matched", "matches": matches}

    priority = {
        "exact": 0, "event_e_to_event": 1, "event_e+strip_e_": 2, "strip_e_": 3,
        "puzzle_script_lang": 4, "kfsprite_E_to_base": 5,
        "kfmiddlefloor_E_to_S": 6, "kfmiddlefloor_E_to_F": 7, "kfmiddlefloor_E_to_G": 8, "kfmiddlefloor_E_to_I": 9,
        "basename_scored": 10, "basename_unique": 11,
    }
    matches.sort(key=lambda x: (priority.get(x[2], 99), x[0], x[1].lower()))
    if priority.get(matches[0][2], 99) <= 9:
        return {"status": "matched_multi" if len(matches) > 1 else "matched", "matches": matches}
    return {"status": "ambiguous", "matches": matches[:8]}


def main():
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    idx = index_orig()

    rows = []
    summary = {
        "total_patch_files": 0,
        "matched_targets": {"base": 0, "keyfree": 0, "puzzle": 0},
        "matched_src_files": 0,
        "matched_multi_src_files": 0,
        "blocked_ext": 0,
        "disallowed_ext": 0,
        "orphan": 0,
        "ambiguous": 0,
        "applied": False,
        "packed": False,
        "index_counts": {k: len(v) for k, v in idx.items()},
    }
    blocked_exts = Counter()
    disallowed_exts = Counter()
    orphan_samples = []
    ambiguous_samples = []

    for p in sorted(PATCH_SRC.rglob("*")):
        if not p.is_file():
            continue
        summary["total_patch_files"] += 1
        rel = norm_rel(p, PATCH_SRC)
        ext = p.suffix.lower()

        if ext in BLOCKED_EXTS:
            summary["blocked_ext"] += 1
            blocked_exts[ext] += 1
            rows.append({"src": rel, "status": "blocked_ext", "ext": ext, "targets": []})
            continue
        if ext not in ALLOWED_EXTS:
            summary["disallowed_ext"] += 1
            disallowed_exts[ext] += 1
            rows.append({"src": rel, "status": "disallowed_ext", "ext": ext, "targets": []})
            continue

        res = resolve_match(rel, idx)
        if res["status"] == "orphan":
            summary["orphan"] += 1
            orphan_samples.append(rel)
            rows.append({"src": rel, "status": "orphan", "targets": []})
        elif res["status"] == "ambiguous":
            summary["ambiguous"] += 1
            ambiguous_samples.append({"src": rel, "candidates": [(n, t, rule) for n, t, rule in res["matches"]]})
            rows.append({"src": rel, "status": "ambiguous", "targets": res["matches"]})
        else:
            summary["matched_src_files"] += 1
            for name, tgt, rule in res["matches"]:
                summary["matched_targets"][name] += 1
            if res["status"] == "matched_multi" or len(res["matches"]) > 1:
                summary["matched_multi_src_files"] += 1
            rows.append({"src": rel, "status": res["status"], "targets": res["matches"]})

    report = {
        "summary": summary,
        "blocked_exts": dict(blocked_exts.most_common()),
        "disallowed_exts": dict(disallowed_exts.most_common()),
        "orphan_samples": orphan_samples[:50],
        "ambiguous_samples": [
            {"src": a["src"], "candidates": [f"{n}:{t} ({rule})" for n, t, rule in a["candidates"]]}
            for a in ambiguous_samples[:50]
        ],
    }

    (REPORT_DIR / "summary.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (REPORT_DIR / "orphans.txt").write_text("\n".join(orphan_samples), encoding="utf-8")
    amb_lines = []
    for a in ambiguous_samples:
        amb_lines.append(a["src"] + " => " + " | ".join([f"{n}:{t} ({rule})" for n, t, rule in a["candidates"]]))
    (REPORT_DIR / "ambiguous.txt").write_text("\n".join(amb_lines), encoding="utf-8")
    with (REPORT_DIR / "mapping.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["src", "status", "targets"])
        for r in rows:
            targets = " | ".join([f"{n}:{t}:{rule}" for n, t, rule in r["targets"]]) if r["targets"] else ""
            w.writerow([r.get("src"), r.get("status"), targets])

    print(json.dumps(report, ensure_ascii=False, indent=2))
    print("--- ORPHANS (up to 20) ---")
    for s in orphan_samples[:20]:
        print(s)
    print("--- AMBIGUOUS (up to 20) ---")
    for s in amb_lines[:20]:
        print(s)


if __name__ == "__main__":
    main()
