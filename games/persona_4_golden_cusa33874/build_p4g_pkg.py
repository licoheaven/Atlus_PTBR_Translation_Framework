import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

# P4G CUSA33874 PT-BR final PKG builder (framework pattern)
WORK = Path(r"C:\P4G_Patch_work")
IMAGE0 = WORK / "ps4_clean_base" / "Image0"
SC0 = WORK / "ps4_clean_base" / "Sc0"
BUILD_OUT = WORK / "build_out"
GP4_OUT = WORK / "build_out" / "P4G_CUSA33874_PTBR.gp4"
PKG_NAME = "P4G_CUSA33874_PTBR_FINAL.pkg"
ORBIS_PUB = Path(r"G:\Atlus_PTBR_Framework\core\tools\orbis-pub-cmd\orbis-pub-cmd.exe")
PASSCODE = "00000000000000000000000000000000"
CONTENT_ID = "EP0177-CUSA33874_00-PERSON4GOLDEP000"
TITLE_ID = "CUSA33874"
VOLUME_TS = "2024-05-11 00:00:00"  # from param.sfo c_date context

# Files we expect to be modified/present
EXPECTED = {
    "data_e_cri.cpk": {"min_size": 100_000_000},
    "data_cri.cpk": {"min_size": 1_000_000_000},
    "data_movie.cpk": {"min_size": 1_000_000_000},
    "eboot.bin": {"min_size": 1_000_000},
    "sce_sys/param.sfo": {"min_size": 100},
    "sce_sys/trophy/trophy00.trp": {"min_size": 1000},
}

PFS_COMPRESS_EXTS = {".cpk", ".usm", ".plt"}
# Files/dirs known to break orbis-pub-cmd img_create for this title when included as regular files.
# Keep them in staging (base intact) but exclude from GP4 packaging.
EXCLUDE_TARG_PREFIXES = ("sce_sys/about/", "sce_sys/changeinfo/")
EXCLUDE_TARG_EXACT = {
    # P4G dump contains both PNG and DDS for icons/pics; orbis-pub-cmd expects PNG system images.
    "sce_sys/icon0.dds",
    "sce_sys/pic0.dds",
    "sce_sys/pic1.dds",
}


def fail(msg):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def _build_dir_tree(paths):
    # paths: list of posix dir paths (no file name)
    root = {}
    for p in paths:
        parts = [x for x in p.split('/') if x]
        node = root
        for part in parts:
            node = node.setdefault(part, {})
    return root


def _emit_dir_xml(node, indent, prefix=""):
    lines = []
    for name in sorted(node.keys()):
        children = node[name]
        path = f"{prefix}/{name}" if prefix else name
        # Skip sce_sys subdirs that are known to cause orbis-pub-cmd issues when declared as rootdir entries,
        # except trophy which is commonly required. Files are still listed in <files>.
        if prefix == "sce_sys" and name in {"about", "changeinfo"}:
            continue
        pad = '  ' * indent
        if children:
            lines.append(f'{pad}<dir targ_name="{name}">')
            lines.extend(_emit_dir_xml(children, indent + 1, path))
            lines.append(f'{pad}</dir>')
        else:
            lines.append(f'{pad}<dir targ_name="{name}"/>')
    return lines


def make_gp4(image0: Path, sc0: Path, gp4_path: Path) -> str:
    files = []
    dir_paths = set()
    # Image0 files
    excluded = []
    for p in sorted(image0.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(image0).as_posix()
        targ = rel
        if any(targ.startswith(prefix) for prefix in EXCLUDE_TARG_PREFIXES) or targ in EXCLUDE_TARG_EXACT:
            excluded.append(targ)
            continue
        orig = str(p.resolve())
        compress = ' pfs_compression="enable"' if p.suffix.lower() in PFS_COMPRESS_EXTS else ""
        files.append(f'    <file targ_path="{targ}" orig_path="{orig}"{compress}/>' )
        parent = Path(rel).parent.as_posix()
        if parent and parent != '.':
            # add all ancestor dirs
            parts = parent.split('/')
            for i in range(1, len(parts)+1):
                dir_paths.add('/'.join(parts[:i]))
    if excluded:
        print(f"WARNING: excluded {len(excluded)} file(s) from GP4 due to orbis-pub-cmd compatibility:")
        for e in excluded:
            print(f"  - {e}")
    # Sc0 files (if any) - include as files too (rare for P4G base)
    if sc0.exists():
        for p in sorted(sc0.rglob("*")):
            if not p.is_file():
                continue
            rel = p.relative_to(sc0).as_posix()
            orig = str(p.resolve())
            files.append(f'    <file targ_path="{rel}" orig_path="{orig}"/>')
            parent = Path(rel).parent.as_posix()
            if parent and parent != '.':
                parts = parent.split('/')
                for i in range(1, len(parts)+1):
                    dir_paths.add('/'.join(parts[:i]))

    tree = _build_dir_tree(sorted(dir_paths))

    # Build GP4
    lines = []
    lines.append('<?xml version="1.1" encoding="utf-8" standalone="yes"?>')
    lines.append('<psproject fmt="gp4" version="1000">')
    lines.append('  <volume>')
    lines.append('    <volume_type>pkg_ps4_app</volume_type>')
    lines.append('    <volume_id>PS4VOLUME</volume_id>')
    lines.append(f'    <volume_ts>{VOLUME_TS}</volume_ts>')
    lines.append(f'    <package content_id="{CONTENT_ID}" passcode="{PASSCODE}" storage_type="digital50" app_type="full"/>')
    lines.append('    <chunk_info chunk_count="1" scenario_count="1">')
    lines.append('      <chunks>')
    lines.append('        <chunk id="0" label="Chunk #0"/>')
    lines.append('      </chunks>')
    lines.append('      <scenarios default_id="0">')
    lines.append('        <scenario id="0" type="sp" initial_chunk_count="1" label="Scenario #0">0</scenario>')
    lines.append('      </scenarios>')
    lines.append('    </chunk_info>')
    lines.append('  </volume>')
    lines.append('  <files>')
    lines.extend(files)
    lines.append('  </files>')
    lines.append('  <rootdir>')
    lines.extend(_emit_dir_xml(tree, 2))
    lines.append('  </rootdir>')
    lines.append('</psproject>')
    return "\n".join(lines) + "\n"


def main():
    if not IMAGE0.is_dir():
        fail(f"Missing Image0: {IMAGE0}")
    if not ORBIS_PUB.exists():
        fail(f"Missing orbis-pub-cmd: {ORBIS_PUB}")
    BUILD_OUT.mkdir(parents=True, exist_ok=True)

    # Validate expected files
    print("== Validating staged files ==")
    for rel, rule in EXPECTED.items():
        p = IMAGE0 / rel
        if not p.exists():
            fail(f"Missing required file: {p}")
        size = p.stat().st_size
        if size < rule["min_size"]:
            fail(f"File too small (possibly incomplete): {p} size={size} min={rule['min_size']}")
        print(f"OK {rel} size={size}")

    # Show modified CPK sizes
    for name in ["data_e_cri.cpk", "data_cri.cpk", "data_movie.cpk"]:
        p = IMAGE0 / name
        print(f"CPK {name}: {p.stat().st_size}")

    # Generate GP4
    gp4 = make_gp4(IMAGE0, SC0, GP4_OUT)
    GP4_OUT.write_text(gp4, encoding="utf-8", newline="\n")
    print(f"GP4 written: {GP4_OUT} ({GP4_OUT.stat().st_size} bytes)")

    # Validate orig_path references
    import re
    orig_paths = re.findall(r'orig_path="([^"]+)"', gp4)
    missing = [p for p in orig_paths if not Path(p).exists()]
    if missing:
        for m in missing[:20]:
            print(f"MISSING: {m}")
        fail(f"GP4 references missing files: {len(missing)}")
    print(f"GP4 orig_path entries verified: {len(orig_paths)}")

    # Ensure trophy/param present in gp4
    must_have = ["sce_sys/trophy/trophy00.trp", "sce_sys/param.sfo", "eboot.bin"]
    for m in must_have:
        if f'targ_path="{m}"' not in gp4:
            fail(f"GP4 missing required targ_path: {m}")
        print(f"GP4 contains: {m}")

    # Build pkg
    pkg_path = BUILD_OUT / PKG_NAME
    if pkg_path.exists():
        pkg_path.unlink()

    env = os.environ.copy()
    env["TEMP"] = str(BUILD_OUT / "_tmp")
    env["TMP"] = str(BUILD_OUT / "_tmp")
    env["TMPDIR"] = str(BUILD_OUT / "_tmp")
    (BUILD_OUT / "_tmp").mkdir(parents=True, exist_ok=True)

    cmd = [
        str(ORBIS_PUB), "img_create",
        "--oformat", "pkg",
        "--no_progress_bar",
        str(GP4_OUT),
        str(BUILD_OUT),
    ]
    print("Running:", " ".join(cmd))
    proc = subprocess.run(cmd, cwd=str(WORK), env=env, capture_output=True, text=True, encoding="utf-8", errors="ignore")
    (BUILD_OUT / "orbis_img_create_stdout.txt").write_text(proc.stdout or "", encoding="utf-8", errors="ignore")
    (BUILD_OUT / "orbis_img_create_stderr.txt").write_text(proc.stderr or "", encoding="utf-8", errors="ignore")
    print(f"orbis-pub-cmd exit_code={proc.returncode}")
    if proc.stdout:
        for line in proc.stdout.strip().splitlines()[-20:]:
            print("STDOUT:", line)
    if proc.stderr:
        for line in proc.stderr.strip().splitlines()[-20:]:
            print("STDERR:", line)
    if proc.returncode != 0:
        fail(f"orbis-pub-cmd failed with exit code {proc.returncode}")

    if not pkg_path.exists():
        pkgs = sorted(BUILD_OUT.glob("*.pkg"), key=lambda x: x.stat().st_mtime, reverse=True)
        if not pkgs:
            fail(f"PKG not found at expected path: {pkg_path}")
        # Rename/move to requested name
        src_pkg = pkgs[0]
        if src_pkg.resolve() != pkg_path.resolve():
            shutil.move(str(src_pkg), str(pkg_path))
            print(f"Renamed generated PKG: {src_pkg.name} -> {pkg_path.name}")
        else:
            print(f"Using generated PKG: {pkg_path}")

    size = pkg_path.stat().st_size
    if size <= 0:
        fail("Generated PKG has invalid size")

    audit = {
        "status": "ok",
        "pkg_path": str(pkg_path),
        "pkg_size": size,
        "gp4_path": str(GP4_OUT),
        "content_id": CONTENT_ID,
        "passcode": PASSCODE,
        "cpk_sizes": {
            "data_e_cri.cpk": (IMAGE0 / "data_e_cri.cpk").stat().st_size,
            "data_cri.cpk": (IMAGE0 / "data_cri.cpk").stat().st_size,
            "data_movie.cpk": (IMAGE0 / "data_movie.cpk").stat().st_size,
        },
        "notes": [
            "Base PKG completo (APP) gerado a partir do dump limpo; sem PKG de update.",
            "CPKs modificados: data_e_cri.cpk (+1914 matches PTBR, preservados 4 arquivos PS4 ausentes no PTBR), data_cri.cpk (+78 matches PTBR + typo fix e550), data_movie.cpk (+3 USM traduzidos).",
            "HexPatch PC-only (.asi/.ini/BMD/tbl) ignorados por risco/incompatibilidade com eboot PS4.",
        ],
    }
    (BUILD_OUT / "build_audit.json").write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"PKG_PATH={pkg_path}")
    print(f"PKG_SIZE={size}")
    print(f"AUDIT={BUILD_OUT / 'build_audit.json'}")


if __name__ == "__main__":
    main()
