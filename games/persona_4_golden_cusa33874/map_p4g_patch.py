import json
import os
import subprocess
import sys
from pathlib import Path

WORK = Path(r"C:\P4G_Patch_work\cpk_work")
WORK.mkdir(parents=True, exist_ok=True)
TOOLS = Path(r"G:\Atlus_PTBR_Framework\core\tools")
CRIFSCLI = TOOLS / "CriFsV2Lib.Cli" / "CriFsCli.exe"

DUMP = Path(r"C:\OpenCodeInf\Projetos\Persona4_patch")
PTBR_UPDATE = DUMP / "P4GPTBR" / "update"
PTBR_CPK = PTBR_UPDATE / "data_e.cpk"
PS4_E_CRI = DUMP / "data_e_cri.cpk"
PS4_CRI = DUMP / "data_cri.cpk"
PS4_MOVIE = DUMP / "data_movie.cpk"

OUT_JSON = WORK / "map_report_full.json"
OUT_TXT = WORK / "map_report.txt"


def run_list(cpk_path: Path):
    cmd = [str(CRIFSCLI), "list", str(cpk_path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="ignore")
    # CriFsCli may print list to stdout; sometimes total/errors to stderr.
    lines = []
    for raw in (proc.stdout or "").splitlines():
        line = raw.strip().replace("\\", "/")
        if not line:
            continue
        if line.upper().startswith("TOTAL:"):
            continue
        lines.append(line)
    # fallback: if stdout empty but stderr has lines that look like paths
    if not lines:
        for raw in (proc.stderr or "").splitlines():
            line = raw.strip().replace("\\", "/")
            if not line or line.upper().startswith("TOTAL:"):
                continue
            if "/" in line or "." in line:
                lines.append(line)
    return lines, proc.returncode, (proc.stderr or "").strip()


def norm(p: str) -> str:
    return p.replace("\\", "/").strip().lower()


def main():
    if not CRIFSCLI.exists():
        print(f"ERROR: CriFsCli not found: {CRIFSCLI}")
        sys.exit(2)
    for p in [PTBR_CPK, PS4_E_CRI, PS4_CRI, PS4_MOVIE, PTBR_UPDATE]:
        if not p.exists():
            print(f"ERROR: missing required path: {p}")
            sys.exit(2)

    print("=== P4G PT-BR -> PS4 (CUSA33874) MAPEAMENTO ===")
    print(f"CriFsCli: {CRIFSCLI}")
    print(f"PTBR update: {PTBR_UPDATE}")
    print()

    # 1) Inspect PTBR update folder (loose files)
    print("[1] Conteudo de P4GPTBR\\update\\ (arquivos soltos/pacotes)")
    loose_files = []
    for root, dirs, files in os.walk(PTBR_UPDATE):
        for fn in files:
            full = Path(root) / fn
            rel = full.relative_to(PTBR_UPDATE).as_posix()
            loose_files.append({"rel": rel, "size": full.stat().st_size, "abs": str(full)})
    loose_files.sort(key=lambda x: x["rel"].lower())
    for item in loose_files:
        print(f"  - {item['rel']} ({item['size']} bytes)")
    print(f"  TOTAL loose entries: {len(loose_files)}")
    print()

    # 2) List CPK contents
    print("[2] Listando CPKs (CriFsCli)...")
    ptbr_entries, rc1, err1 = run_list(PTBR_CPK)
    e_entries, rc2, err2 = run_list(PS4_E_CRI)
    m_entries, rc3, err3 = run_list(PS4_CRI)
    mv_entries, rc4, err4 = run_list(PS4_MOVIE)
    print(f"  PTBR data_e.cpk        : {len(ptbr_entries)} entries (rc={rc1})")
    print(f"  PS4 data_e_cri.cpk     : {len(e_entries)} entries (rc={rc2})")
    print(f"  PS4 data_cri.cpk       : {len(m_entries)} entries (rc={rc3})")
    print(f"  PS4 data_movie.cpk     : {len(mv_entries)} entries (rc={rc4})")
    if err1: print(f"  [warn] ptbr list stderr: {err1[:200]}")
    if err2: print(f"  [warn] e_cri list stderr: {err2[:200]}")
    if err3: print(f"  [warn] cri list stderr: {err3[:200]}")
    if err4: print(f"  [warn] movie list stderr: {err4[:200]}")
    print()

    e_map = {norm(x): x for x in e_entries}
    m_map = {norm(x): x for x in m_entries}
    mv_map = {norm(x): x for x in mv_entries}
    pt_set = {norm(x) for x in ptbr_entries}

    matched_e = []
    matched_m_only = []
    not_found = []
    for x in ptbr_entries:
        k = norm(x)
        if k in e_map:
            matched_e.append(x)
        elif k in m_map:
            matched_m_only.append(x)
        else:
            not_found.append(x)

    e_missing_from_pt = [x for x in e_entries if norm(x) not in pt_set]

    # 3) Cross-reference loose top-level files against PS4 targets
    print("[3] Cruzamento dos arquivos soltos de P4GPTBR\\update\\ com PS4")
    loose_mapping = []
    for item in loose_files:
        rel = item["rel"]
        name = Path(rel).name.lower()
        kind = "unknown"
        target = None
        note = ""
        if rel.lower() == "data_e.cpk":
            kind = "cpk_package"
            target = "data_e_cri.cpk (candidato de substituicao/merge; NOME DIFERENTE)"
            note = "Pacote PT-BR (PC) com 2017 entradas; PS4 data_e_cri.cpk tem 1918. Requer estrategia de injecao/merge, nao copia cega."
        elif name.endswith('.asi'):
            kind = "pc_plugin"
            target = "NENHUM (PC-only ASI loader plugin)"
            note = "Nao aplicavel no PS4."
        elif name.lower().endswith('.ini'):
            kind = "pc_config"
            target = "NENHUM (config de HexPatcher PC)"
            note = "Nao aplicavel no PS4; pode conter pistas de patches manuais."
        elif rel.lower().startswith('hexpatch/'):
            kind = "hexpatch_payload"
            # try to find by basename in cpks
            bn = Path(rel).name.lower()
            in_e = [v for k,v in e_map.items() if k.split('/')[-1] == bn]
            in_m = [v for k,v in m_map.items() if k.split('/')[-1] == bn]
            if in_e:
                target = f"data_e_cri.cpk: {in_e[:3]}"
                note = "Basename encontrado em data_e_cri.cpk (verificar se e o mesmo asset)."
            elif in_m:
                target = f"data_cri.cpk: {in_m[:3]}"
                note = "Basename encontrado em data_cri.cpk (verificar se e o mesmo asset)."
            else:
                target = "NAO ENCONTRADO por basename em data_e_cri.cpk/data_cri.cpk"
                note = "Payload de HexPatcher (PC). Provavel patch de memoria/arquivo especifico; exige analise manual."
        else:
            # generic: try exact path match
            k = norm(rel)
            if k in e_map:
                kind = "exact_match_e"
                target = f"data_e_cri.cpk:{e_map[k]}"
            elif k in m_map:
                kind = "exact_match_main"
                target = f"data_cri.cpk:{m_map[k]}"
            else:
                kind = "no_match"
                target = "NAO ENCONTRADO"
        loose_mapping.append({"file": rel, "size": item["size"], "kind": kind, "target": target, "note": note})
        print(f"  - {rel}")
        print(f"      tipo={kind} size={item['size']}")
        print(f"      alvo={target}")
        if note:
            print(f"      obs={note}")
    print()

    # 4) Not found details
    print("[4] Entradas do PTBR data_e.cpk SEM correspondencia em data_e_cri.cpk/data_cri.cpk")
    not_found_detail = []
    for x in not_found:
        k = norm(x)
        detail = {"path": x, "found_in_data_movie_cpk": k in mv_map}
        bn = x.split('/')[-1].lower()
        e_bn = [v for kk,v in e_map.items() if kk.split('/')[-1] == bn]
        m_bn = [v for kk,v in m_map.items() if kk.split('/')[-1] == bn]
        mv_bn = [v for kk,v in mv_map.items() if kk.split('/')[-1] == bn]
        if e_bn: detail['basename_matches_data_e_cri'] = e_bn[:5]
        if m_bn: detail['basename_matches_data_cri'] = m_bn[:5]
        if mv_bn: detail['basename_matches_data_movie'] = mv_bn[:5]
        not_found_detail.append(detail)
        print(f"  - {x}")
        for kk,vv in detail.items():
            if kk == 'path': continue
            if vv:
                print(f"      {kk}: {vv}")
    print(f"  TOTAL: {len(not_found_detail)}")
    print()

    # 5) Missing from PTBR but present in PS4 data_e_cri
    print("[5] Entradas presentes no PS4 data_e_cri.cpk mas AUSENTES no PTBR data_e.cpk")
    for x in e_missing_from_pt:
        print(f"  - {x}")
    print(f"  TOTAL: {len(e_missing_from_pt)}")
    print()

    # 6) Summary
    summary = {
        "ptbr_update_loose_files": len(loose_files),
        "ptbr_data_e_cpk_entries": len(ptbr_entries),
        "ps4_data_e_cri_entries": len(e_entries),
        "ps4_data_cri_entries": len(m_entries),
        "ps4_data_movie_entries": len(mv_entries),
        "matched_in_data_e_cri": len(matched_e),
        "matched_only_in_data_cri": len(matched_m_only),
        "not_found_in_data_e_cri_or_data_cri": len(not_found),
        "ps4_data_e_cri_missing_from_ptbr_cpk": len(e_missing_from_pt),
        "sizes": {
            "ptbr_data_e_cpk_bytes": PTBR_CPK.stat().st_size,
            "ps4_data_e_cri_bytes": PS4_E_CRI.stat().st_size,
            "ps4_data_cri_bytes": PS4_CRI.stat().st_size,
            "ps4_data_movie_bytes": PS4_MOVIE.stat().st_size,
        }
    }
    print("[6] RESUMO")
    for k,v in summary.items():
        print(f"  {k}: {v}")

    report = {
        "summary": summary,
        "loose_files": loose_mapping,
        "matched_in_data_e_cri_count": len(matched_e),
        "matched_only_in_data_cri_count": len(matched_m_only),
        "matched_only_in_data_cri": matched_m_only,
        "not_found": not_found_detail,
        "data_e_cri_missing_from_ptbr": e_missing_from_pt,
        "notes": [
            "PTBR update traz um data_e.cpk (PC) com nome diferente do PS4 (data_e_cri.cpk).",
            "PTBR data_e.cpk e MUITO maior que PS4 data_e_cri.cpk (482MB vs 134MB) e contem entradas que no PS4 existem em data_cri.cpk (78) e algumas nao encontradas (25).",
            "Ha 4 arquivos do data_e_cri.cpk PS4 ausentes no PTBR data_e.cpk (font/game_helpx2.spr e 3 TMX de picture) - risco de regressao se substituir o CPK inteiro cegamente.",
            "HexPatch/*.BMD|*.tbl e arquivos .ASI/.ini sao artefatos de patch PC (HexPatcher) e nao mapeiam diretamente para arquivos do CPK PS4.",
            "Nao recompilar/nao substituir CPKs antes de definir estrategia segura."
        ]
    }
    OUT_JSON.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    # also plain text
    lines = []
    lines.append("P4G PT-BR -> PS4 mapping report")
    lines.append(json.dumps(summary, ensure_ascii=False, indent=2))
    OUT_TXT.write_text("\n".join(lines), encoding="utf-8")
    print()
    print(f"Report JSON: {OUT_JSON}")
    print(f"Report TXT : {OUT_TXT}")

if __name__ == '__main__':
    main()
