import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

WORKSPACE = Path(r"C:\OpenCodeInf\Projetos\Catherine_Patch")
WORK = Path(r"G:\Catherine_Patch_work")
CLEAN_BASE = WORKSPACE / "ps4_clean_base"
CPK_NEW = WORK / "cpk_new"
STAGE = WORK / "pkg_stage"
PKG_OUT = WORK / "pkg_out"
TEMP_ORBIS = WORK / "temp_orbis"
GP4_OUT = WORK / "CUSA15036-final-v2.gp4"
AUDIT_JSON = WORK / "rpa_audit.json"
ORBIS_PUB = WORKSPACE / "tools" / "orbis-pub-cmd" / "orbis-pub-cmd.exe"
TEMPLATE_GP4 = CLEAN_BASE / "CUSA15036-final.gp4"
PASSCODE = "00000000000000000000000000000000"
EXPECTED_PATCH_SIZE = 22854176
PKG_NAME = "Catherine_Full_Body_PTBR_FINAL_v2.pkg"


def fail(msg):
    print(f"ERROR: {msg}", file=sys.stderr)
    sys.exit(1)


def copytree_clean(src, dst):
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(src, dst)


def main():
    # 1) Validate v2 CPKs exist and size > 0
    cpk_names = ["Base.cpk", "Keyfree.cpk", "Puzzle.cpk"]
    for name in cpk_names:
        p = CPK_NEW / name
        if not p.exists():
            fail(f"Missing CPK: {p}")
        size = p.stat().st_size
        if size <= 0:
            fail(f"CPK has invalid size: {p} size={size}")
        print(f"OK CPK {name} size={size}")

    if not TEMPLATE_GP4.exists():
        fail(f"Missing template GP4: {TEMPLATE_GP4}")
    if not ORBIS_PUB.exists():
        fail(f"Missing orbis-pub-cmd: {ORBIS_PUB}")

    # Ensure dirs
    TEMP_ORBIS.mkdir(parents=True, exist_ok=True)
    PKG_OUT.mkdir(parents=True, exist_ok=True)
    STAGE.mkdir(parents=True, exist_ok=True)

    # 2) Copy clean structure Image0/Sc0 to pkg_stage (do not alter ps4_clean_base)
    src_image0 = CLEAN_BASE / "Image0"
    src_sc0 = CLEAN_BASE / "Sc0"
    if not src_image0.is_dir():
        fail(f"Missing source: {src_image0}")
    if not src_sc0.is_dir():
        fail(f"Missing source: {src_sc0}")

    print("Copying Image0...")
    copytree_clean(src_image0, STAGE / "Image0")
    print("Copying Sc0...")
    copytree_clean(src_sc0, STAGE / "Sc0")

    # 3) Replace Base/Keyfree/Puzzle in staging with v2 versions; keep Patch.cpk validated
    stage_data = STAGE / "Image0" / "data"
    if not stage_data.is_dir():
        fail(f"Missing staging data dir: {stage_data}")

    for name in cpk_names:
        src = CPK_NEW / name
        dst = stage_data / name
        shutil.copy2(src, dst)
        copied_size = dst.stat().st_size
        if copied_size != src.stat().st_size:
            fail(f"Copy size mismatch for {name}: {copied_size} != {src.stat().st_size}")
        print(f"Replaced {name} size={copied_size}")

    patch_path = stage_data / "Patch.cpk"
    if not patch_path.exists():
        fail(f"Missing Patch.cpk in staging: {patch_path}")
    patch_size = patch_path.stat().st_size
    if patch_size != EXPECTED_PATCH_SIZE:
        fail(f"Patch.cpk size mismatch: {patch_size} != {EXPECTED_PATCH_SIZE}")
    print(f"Patch.cpk OK size={patch_size}")

    # 4) Generate updated GP4 pointing to pkg_stage Image0/Sc0
    template = TEMPLATE_GP4.read_text(encoding="utf-8", errors="ignore")
    old_image0 = str((CLEAN_BASE / "Image0").resolve())
    old_sc0 = str((CLEAN_BASE / "Sc0").resolve())
    new_image0 = str((STAGE / "Image0").resolve())
    new_sc0 = str((STAGE / "Sc0").resolve())

    gp4 = template
    # Replace both slash styles just in case
    replacements = [
        (old_image0, new_image0),
        (old_sc0, new_sc0),
        (old_image0.replace("\\", "/"), new_image0.replace("\\", "/")),
        (old_sc0.replace("\\", "/"), new_sc0.replace("\\", "/")),
        (r"C:\OpenCodeInf\Projetos\Catherine_Patch\ps4_clean_base\Image0", new_image0),
        (r"C:\OpenCodeInf\Projetos\Catherine_Patch\ps4_clean_base\Sc0", new_sc0),
    ]
    for old, new in replacements:
        if old in gp4:
            gp4 = gp4.replace(old, new)

    # Sanity: ensure staging paths appear and clean_base paths do not remain for Image0/Sc0
    if str(STAGE / "Image0") not in gp4 and str((STAGE / "Image0").resolve()) not in gp4:
        # try normalized check
        if new_image0.lower() not in gp4.lower():
            fail("GP4 replacement failed: staging Image0 path not found in generated gp4")
    # check no stale clean_base Image0/Sc0 refs
    stale_markers = [
        r"C:\OpenCodeInf\Projetos\Catherine_Patch\ps4_clean_base\Image0",
        r"C:\OpenCodeInf\Projetos\Catherine_Patch\ps4_clean_base\Sc0",
    ]
    for marker in stale_markers:
        if marker.lower() in gp4.lower():
            fail(f"GP4 still contains stale path: {marker}")

    GP4_OUT.write_text(gp4, encoding="utf-8", newline="\n")
    print(f"GP4 written: {GP4_OUT} size={GP4_OUT.stat().st_size}")

    # Validate all orig_path files referenced by GP4 exist
    import re
    orig_paths = re.findall(r'orig_path="([^"]+)"', gp4)
    missing = []
    for p in orig_paths:
        pp = Path(p)
        if not pp.exists():
            missing.append(p)
    if missing:
        print(f"MISSING_ORIG_PATH_COUNT={len(missing)}", file=sys.stderr)
        for m in missing[:20]:
            print(f"MISSING: {m}", file=sys.stderr)
        fail(f"GP4 references missing files (count={len(missing)})")
    print(f"GP4 orig_path entries verified: {len(orig_paths)}")

    # Build PKG with controlled env (TEMP/TMP on G:)
    env = os.environ.copy()
    env["TEMP"] = str(TEMP_ORBIS)
    env["TMP"] = str(TEMP_ORBIS)
    env["TMPDIR"] = str(TEMP_ORBIS)

    pkg_path = PKG_OUT / PKG_NAME
    if pkg_path.exists():
        pkg_path.unlink()

    cmd = [
        str(ORBIS_PUB),
        "img_create",
        "--oformat", "pkg",
        "--no_progress_bar",
        str(GP4_OUT),
        str(PKG_OUT),
    ]
    print("Running:", " ".join(cmd))
    proc = subprocess.run(
        cmd,
        cwd=str(WORK),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="ignore",
    )
    # Save logs to G: (not C:)
    (WORK / "orbis_img_create_stdout.txt").write_text(proc.stdout or "", encoding="utf-8", errors="ignore")
    (WORK / "orbis_img_create_stderr.txt").write_text(proc.stderr or "", encoding="utf-8", errors="ignore")
    print(f"orbis-pub-cmd exit_code={proc.returncode}")
    if proc.stdout:
        lines = proc.stdout.strip().splitlines()
        for line in lines[-20:]:
            print("STDOUT:", line)
    if proc.stderr:
        lines = proc.stderr.strip().splitlines()
        for line in lines[-20:]:
            print("STDERR:", line)

    if proc.returncode != 0:
        fail(f"orbis-pub-cmd failed with exit code {proc.returncode}")

    if not pkg_path.exists():
        # maybe it created with a different name; look for newest pkg
        pkgs = sorted(PKG_OUT.glob("*.pkg"), key=lambda x: x.stat().st_mtime, reverse=True)
        if not pkgs:
            fail(f"PKG not found at expected path: {pkg_path}")
        pkg_path = pkgs[0]
        print(f"Using generated PKG: {pkg_path}")

    pkg_size = pkg_path.stat().st_size
    if pkg_size <= 0:
        fail(f"Generated PKG has invalid size: {pkg_path}")

    # 5) Save audit JSON
    audit = {
        "status": "ok",
        "pkg_path": str(pkg_path),
        "pkg_size": pkg_size,
        "cpk_sizes": {
            "Base.cpk": (stage_data / "Base.cpk").stat().st_size,
            "Keyfree.cpk": (stage_data / "Keyfree.cpk").stat().st_size,
            "Puzzle.cpk": (stage_data / "Puzzle.cpk").stat().st_size,
            "Patch.cpk": (stage_data / "Patch.cpk").stat().st_size,
        },
        "source_cpks": {
            "Base.cpk": str(CPK_NEW / "Base.cpk"),
            "Keyfree.cpk": str(CPK_NEW / "Keyfree.cpk"),
            "Puzzle.cpk": str(CPK_NEW / "Puzzle.cpk"),
        },
        "patch_expected_size": EXPECTED_PATCH_SIZE,
        "patch_validated": (stage_data / "Patch.cpk").stat().st_size == EXPECTED_PATCH_SIZE,
        "gp4_path": str(GP4_OUT),
        "staging_dir": str(STAGE),
        "temp_dir": str(TEMP_ORBIS),
        "orbis_exit_code": proc.returncode,
        "notes": [
            "Patch.cpk mantido do ps4_clean_base (22.854.176 bytes) sem alteracao.",
            "Nenhum artefato de build gravado em C: pelo script; TEMP/TMP apontaram para G:\\Catherine_Patch_work\\temp_orbis.",
            "CPKs v2 copiados de G:\\Catherine_Patch_work\\cpk_new para staging."
        ],
    }
    AUDIT_JSON.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"AUDIT_JSON={AUDIT_JSON}")
    print(f"PKG_PATH={pkg_path}")
    print(f"PKG_SIZE={pkg_size}")


if __name__ == "__main__":
    main()
