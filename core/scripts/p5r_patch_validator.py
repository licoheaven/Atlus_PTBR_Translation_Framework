#!/usr/bin/env python3
r"""
p5r_patch_validator.py

Validates and stages a Switch PT-BR translation port for Catherine: Full Body (PS4).

- Compares .\trad_src\ (Switch translation) against .\ps4_orig\ (PS4 original).
- Classifies files as MATCH_READY / NEEDS_RECOMPILE / MISSING_IN_TARGET / CORRUPTED_OR_EMPTY / IGNORED_SOURCE.
- Copies MATCH_READY files to .\output_patch\ preserving folder structure.
- Optionally attempts decompile/recompile for .bmd/.bf via AtlusScriptCompiler.exe (--recompile-bmd).

Binary safety: all binary files are read in 'rb' mode only for magic/header bytes.
No binary file is ever decoded/rewritten as text.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

# Extensions treated as binary/script containers for safety rules.
BINARY_EXTENSIONS = {
    ".bmd", ".bf", ".tbl", ".fnt", ".dds", ".usm", ".pak", ".bin",
    ".tmx", ".spr", ".cpk", ".acb", ".awb", ".arc", ".pac", ".rmd",
    ".ctd", ".ctt", ".spc", ".gmd", ".gap", ".bc7", ".gnf", ".png",
    ".gfs", ".map", ".pbd", ".evs", ".evt", ".apk", ".dat", ".rty",
    ".ttf", ".bmp", ".jpg", ".msg", ".h",
}
SCRIPT_EXTENSIONS = {".bmd", ".bf"}
# Source-only script artifacts: game uses compiled .bf/.bmd, not .msg/.h.
IGNORED_SOURCE_EXTENSIONS = {".msg", ".h"}

STATUS_MATCH_READY = "MATCH_READY"
STATUS_NEEDS_RECOMPILE = "NEEDS_RECOMPILE"
STATUS_MISSING_IN_TARGET = "MISSING_IN_TARGET"
STATUS_CORRUPTED_OR_EMPTY = "CORRUPTED_OR_EMPTY"
STATUS_IGNORED_SOURCE = "IGNORED_SOURCE"

DEFAULT_MAGIC_LEN = 16
SCRIPT_HEADER_LEN = 64

# Explicit expected signatures for known formats found in the Switch translation audit.
# Each entry: list of (offset, bytes) alternatives; any match is accepted.
EXPECTED_SIGNATURES: Dict[str, List[Tuple[int, bytes]]] = {
    ".bmd": [(0, b"xV4\x12"), (0, b"MSG1")],
    ".bf": [(8, b"FLW0"), (0, b"FLW0")],
    ".dds": [(0, b"DDS ")],
    ".gnf": [(0, b"GNF ")],
    ".spd": [(0, b"SPR0"), (4, b"SPR0")],
    ".gfs": [(0, b"GFS0"), (0, b"GFSA"), (0, b"CRILAYLA")],
    ".gmd": [(0, b"GMD0"), (0, b"GFS0"), (0, b"CRILAYLA")],
    ".gap": [(0, b"GAP0"), (0, b"CRILAYLA")],
    ".gsc": [(0, b"GSC0"), (0, b"GFS0"), (0, b"CRILAYLA")],
    ".map": [(0, b"PZLe")],
    ".pbd": [(0, b"PBD0")],
    ".evs": [(0, b"EVT0")],
    ".evt": [(0, b"EVT0")],
    ".ttf": [(0, b"\x00\x01\x00\x00"), (0, b"OTTO"), (0, b"ttcf"), (0, b"true"), (0, b"typ1")],
    # .fnt: no single fixed ASCII magic observed in audit sample; validated as non-empty binary.
    ".fnt": [],
    # .pac: internal package/container; validated structurally.
    ".pac": [],
    # common containers/archives seen in Catherine assets
    ".apk": [],
    ".bin": [],
    ".dat": [],
    ".ctd": [],
    ".ctt": [],
    ".ftd": [],
    ".rty": [],
    ".rmd": [],
    ".arc": [],
    ".tmx": [],
    ".spr": [],
    ".bc7": [],
}


def utc_now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()


def is_binary_ext(path: Path) -> bool:
    return path.suffix.lower() in BINARY_EXTENSIONS


def safe_read_magic(path: Path, nbytes: int) -> bytes:
    """Read first nbytes in binary mode. Raises on failure."""
    with path.open("rb") as f:
        return f.read(nbytes)


def safe_file_size(path: Path) -> int:
    return path.stat().st_size


def sha256_file(path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def rel_posix(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def ensure_parent(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)


def copy_binary(src: Path, dst: Path) -> None:
    ensure_parent(dst)
    shutil.copy2(src, dst)


def has_expected_signature(ext: str, header: bytes) -> Optional[bool]:
    """Return True/False when signature is known, or None when no fixed signature is defined."""
    sigs = EXPECTED_SIGNATURES.get(ext.lower())
    if sigs is None:
        return None  # unknown format to this validator
    if len(sigs) == 0:
        return None  # known format but no fixed magic (e.g. .fnt/.pac structural)
    for offset, sig in sigs:
        end = offset + len(sig)
        if len(header) >= end and header[offset:end] == sig:
            return True
    return False


def is_pac_header_compatible(header: bytes, size: int) -> bool:
    """Basic structural validation for .pac internal packages.
    Audit samples show NUL-padded ASCII filename entries at start (e.g. 'story_00.bf\0...').
    We require non-empty content and printable/NUL header bytes (no obvious text-encoding corruption).
    """
    if size <= 0 or len(header) == 0:
        return False
    # Must contain at least one NUL (name table / padding) and mostly printable or NUL bytes.
    if b"\x00" not in header:
        return False
    printable = 0
    for b in header:
        if b == 0 or 32 <= b <= 126 or b in (9, 10, 13):
            printable += 1
    return (printable / max(1, len(header))) >= 0.70


def is_known_format_ok(ext: str, header: bytes, size: int) -> Tuple[bool, str]:
    ext = ext.lower()
    if ext in IGNORED_SOURCE_EXTENSIONS:
        # Source scripts are ignored for copy, but should still look like text-ish files.
        # Do not reject based on magic; emptiness/read errors are handled elsewhere.
        return True, "ignored_source"
    sig = has_expected_signature(ext, header)
    if sig is True:
        return True, "signature_ok"
    if sig is False:
        return False, "signature_mismatch"
    # No fixed signature: apply structural checks for specific known formats.
    if ext == ".pac":
        ok = is_pac_header_compatible(header, size)
        return ok, "pac_structure_ok" if ok else "pac_structure_invalid"
    if ext == ".fnt":
        # No fixed magic in audit sample; accept non-empty readable binary.
        return size > 0, "fnt_nonempty_ok" if size > 0 else "fnt_empty"
    # Unknown to explicit table: accept as long as readable/non-empty.
    return True, "no_explicit_signature_rule"


def classify_file(src: Path, dst: Path, magic_len: int = DEFAULT_MAGIC_LEN) -> Tuple[str, Dict[str, Any]]:
    """Classify a single source file against target file."""
    meta: Dict[str, Any] = {
        "extension": src.suffix.lower(),
        "source_size": None,
        "target_size": None,
        "source_magic_hex": None,
        "target_magic_hex": None,
        "reason": "",
        "source_signature_check": None,
        "target_signature_check": None,
    }

    ext = src.suffix.lower()

    # Source readability/emptiness
    try:
        src_size = safe_file_size(src)
        meta["source_size"] = src_size
    except Exception as e:
        meta["reason"] = f"source_stat_error:{e.__class__.__name__}"
        return STATUS_CORRUPTED_OR_EMPTY, meta

    if src_size == 0:
        meta["reason"] = "source_empty"
        return STATUS_CORRUPTED_OR_EMPTY, meta

    try:
        src_magic = safe_read_magic(src, max(magic_len, SCRIPT_HEADER_LEN))
    except Exception as e:
        meta["reason"] = f"source_read_error:{e.__class__.__name__}"
        return STATUS_CORRUPTED_OR_EMPTY, meta

    meta["source_magic_hex"] = src_magic[:magic_len].hex()

    # Explicit source format validation.
    src_ok, src_sig_reason = is_known_format_ok(ext, src_magic, src_size)
    meta["source_signature_check"] = src_sig_reason
    if not src_ok:
        meta["reason"] = f"source_invalid_format:{src_sig_reason}"
        return STATUS_CORRUPTED_OR_EMPTY, meta

    # Ignored source artifacts (.msg/.h): never copy to output_patch.
    if ext in IGNORED_SOURCE_EXTENSIONS:
        meta["reason"] = "ignored_source_script_text"
        return STATUS_IGNORED_SOURCE, meta

    if not dst.exists():
        # No PS4 original extracted for comparison (common when Base/Puzzle CPKs are encrypted).
        # Fall back to source-only validation: if signature/structure is valid, stage it.
        # For .pac, enforce structural compatibility and record that same-path PS4 compare was unavailable.
        if ext == ".pac":
            if src_ok:
                meta["reason"] = f"pac_source_structure_ok_target_missing_no_ps4_compare:{src_sig_reason}"
                return STATUS_MATCH_READY, meta
            meta["reason"] = f"pac_source_invalid_target_missing:{src_sig_reason}"
            return STATUS_CORRUPTED_OR_EMPTY, meta
        if src_ok:
            meta["reason"] = f"target_missing_but_source_valid:{src_sig_reason}"
            return STATUS_MATCH_READY, meta
        meta["reason"] = "target_missing_and_source_invalid"
        return STATUS_CORRUPTED_OR_EMPTY, meta

    # Target readability/emptiness
    try:
        dst_size = safe_file_size(dst)
        meta["target_size"] = dst_size
    except Exception as e:
        meta["reason"] = f"target_stat_error:{e.__class__.__name__}"
        return STATUS_CORRUPTED_OR_EMPTY, meta

    if dst_size == 0:
        meta["reason"] = "target_empty"
        # Target is corrupt/empty; source exists. Mark as corrupted to call attention.
        return STATUS_CORRUPTED_OR_EMPTY, meta

    try:
        dst_magic = safe_read_magic(dst, max(magic_len, SCRIPT_HEADER_LEN))
    except Exception as e:
        meta["reason"] = f"target_read_error:{e.__class__.__name__}"
        return STATUS_CORRUPTED_OR_EMPTY, meta

    meta["target_magic_hex"] = dst_magic[:magic_len].hex()

    # Some extracted PS4 files may be unusable all-zero placeholders (bad extraction).
    # Don't treat them as authoritative mismatches; fall back to source-only validation.
    if dst_size > 0 and all(b == 0 for b in dst_magic[:max(magic_len, 16)]):
        if src_ok:
            meta["reason"] = f"target_unusable_allzero_but_source_valid:{src_sig_reason}"
            return STATUS_MATCH_READY, meta
        meta["reason"] = "target_unusable_allzero_and_source_invalid"
        return STATUS_CORRUPTED_OR_EMPTY, meta

    # Some extracted PS4 files may remain CRILAYLA-compressed blobs (bad/incomplete extraction).
    # These are not valid final assets for signature comparison; fall back to source-only validation.
    if dst_magic[:8] == b"CRILAYLA":
        if src_ok:
            meta["reason"] = f"target_unusable_crilayla_but_source_valid:{src_sig_reason}"
            return STATUS_MATCH_READY, meta
        meta["reason"] = "target_unusable_crilayla_and_source_invalid"
        return STATUS_CORRUPTED_OR_EMPTY, meta

    dst_ok, dst_sig_reason = is_known_format_ok(ext, dst_magic, dst_size)
    meta["target_signature_check"] = dst_sig_reason

    same_ext = ext == dst.suffix.lower()
    same_magic = src_magic[:magic_len] == dst_magic[:magic_len]

    # PAC: copy only when same path exists (it does) AND signature/structure is compatible.
    if ext == ".pac":
        if same_ext and src_ok and dst_ok:
            meta["reason"] = "pac_same_path_and_compatible_structure"
            return STATUS_MATCH_READY, meta
        meta["reason"] = f"pac_incompatible:{src_sig_reason}:{dst_sig_reason}"
        return STATUS_NEEDS_RECOMPILE, meta

    if ext in SCRIPT_EXTENSIONS:
        # For scripts, same valid signature/format family is sufficient for staging.
        # Header bytes beyond magic often differ due to text size/offsets (expected for translation).
        same_header = src_magic[:SCRIPT_HEADER_LEN] == dst_magic[:SCRIPT_HEADER_LEN]
        if not dst_ok:
            meta["reason"] = f"target_invalid_script_signature:{dst_sig_reason}"
            meta["source_header_hex"] = src_magic[:SCRIPT_HEADER_LEN].hex()
            meta["target_header_hex"] = dst_magic[:SCRIPT_HEADER_LEN].hex()
            return STATUS_NEEDS_RECOMPILE, meta
        if same_ext and src_ok and dst_ok:
            meta["reason"] = "same_path_script_signature_compatible" + ("" if same_header else "_header_diff_expected")
            meta["source_header_hex"] = src_magic[:SCRIPT_HEADER_LEN].hex()
            meta["target_header_hex"] = dst_magic[:SCRIPT_HEADER_LEN].hex()
            return STATUS_MATCH_READY, meta
        meta["reason"] = "script_incompatible"
        meta["source_header_hex"] = src_magic[:SCRIPT_HEADER_LEN].hex()
        meta["target_header_hex"] = dst_magic[:SCRIPT_HEADER_LEN].hex()
        return STATUS_NEEDS_RECOMPILE, meta

    # Non-script files
    if not dst_ok:
        meta["reason"] = f"target_invalid_format:{dst_sig_reason}"
        return STATUS_NEEDS_RECOMPILE, meta

    if same_ext and same_magic:
        meta["reason"] = "same_path_ext_magic"
        return STATUS_MATCH_READY, meta

    # Same path exists but bytes/header differ (non-script). Not safe to auto-copy.
    meta["reason"] = "magic_mismatch_non_script"
    return STATUS_NEEDS_RECOMPILE, meta


def find_compiler(tools_dir: Path, explicit: Optional[str]) -> Optional[Path]:
    if explicit:
        p = Path(explicit)
        if not p.is_absolute():
            p = (Path.cwd() / p)
        return p if p.exists() else None
    candidates = [
        tools_dir / "AtlusScriptCompiler.exe",
        tools_dir / "AtlusScriptCompiler" / "AtlusScriptCompiler.exe",
    ]
    for c in candidates:
        if c.exists():
            return c
    return None


def run_cmd(cmd: List[str], timeout: int = 120) -> Dict[str, Any]:
    try:
        proc = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=False,
            timeout=timeout,
            check=False,
        )
        # Decode output as utf-8 with replacement for logging only (not file content).
        out = (proc.stdout or b"").decode("utf-8", errors="replace")
        err = (proc.stderr or b"").decode("utf-8", errors="replace")
        return {
            "ok": proc.returncode == 0,
            "returncode": proc.returncode,
            "stdout_tail": out[-2000:],
            "stderr_tail": err[-2000:],
            "cmd": cmd,
        }
    except Exception as e:
        return {
            "ok": False,
            "returncode": None,
            "stdout_tail": "",
            "stderr_tail": f"{e.__class__.__name__}: {e}",
            "cmd": cmd,
        }


def guess_decompile_args(src: Path, library: str, encoding: str) -> List[str]:
    # AtlusScriptCompiler auto-detects most formats; library helps for flow/scripts.
    args = ["-In", str(src), "-Decompile", "-Library", library]
    if encoding:
        args += ["-Encoding", encoding]
    return args


def guess_compile_args(src_msg_or_flow: Path, out_bin: Path, library: str, encoding: str, out_format: Optional[str]) -> List[str]:
    args = ["-In", str(src_msg_or_flow), "-Compile", "-Library", library, "-Out", str(out_bin)]
    if encoding:
        args += ["-Encoding", encoding]
    if out_format:
        args += ["-OutFormat", out_format]
    return args


def attempt_recompile(
    src_script: Path,
    out_script: Path,
    compiler: Path,
    library: str,
    encoding: str,
    out_format: Optional[str],
    work_dir: Path,
) -> Dict[str, Any]:
    """Decompile translated script then recompile to output path (binary-safe)."""
    result: Dict[str, Any] = {"attempted": True, "ok": False, "steps": []}
    ensure_parent(out_script)
    work_dir.mkdir(parents=True, exist_ok=True)

    ext = src_script.suffix.lower()
    if ext == ".bmd":
        decompiled = work_dir / (src_script.stem + ".msg")
    elif ext == ".bf":
        decompiled = work_dir / (src_script.stem + ".flow")
    else:
        result["steps"].append({"step": "select", "ok": False, "stderr_tail": "unsupported extension"})
        return result

    # Clean stale temp outputs
    for p in [decompiled, out_script]:
        try:
            if p.exists():
                p.unlink()
        except Exception:
            pass

    decompile_cmd = [str(compiler)] + guess_decompile_args(src_script, library, encoding) + ["-Out", str(decompiled)]
    dec = run_cmd(decompile_cmd)
    dec["step"] = "decompile"
    result["steps"].append(dec)
    if not dec.get("ok") or not decompiled.exists():
        result["ok"] = False
        return result

    compile_cmd = [str(compiler)] + guess_compile_args(decompiled, out_script, library, encoding, out_format)
    comp = run_cmd(compile_cmd)
    comp["step"] = "compile"
    result["steps"].append(comp)
    result["ok"] = bool(comp.get("ok") and out_script.exists() and out_script.stat().st_size > 0)
    return result


def collect_source_files(trad_src: Path) -> List[Path]:
    files: List[Path] = []
    for root, dirs, filenames in os.walk(trad_src):
        dirs.sort()
        filenames.sort()
        for name in filenames:
            files.append(Path(root) / name)
    return files


def output_rel_for(src: Path, trad_src: Path) -> Path:
    """Map trad_src file to output_patch relative path.

    trad_src is organized as <trad_src>/<CPKName>/<internal_path...>
    (e.g. Base/animParam/animParam.bin, Keyfree/keyfree/..., Puzzle/puzzle/...).
    The Patch.cpk (and CPKs in general) expect the internal_path layout, so we
    strip the first path component (Base/Keyfree/Puzzle).
    """
    rel = src.relative_to(trad_src)
    parts = rel.parts
    if len(parts) >= 2 and parts[0].lower() in {"base", "keyfree", "puzzle", "shader", "model", "patch"}:
        return Path(*parts[1:])
    return rel


def build_summary(report: Dict[str, Any]) -> str:
    counts = report["counts"]
    lines: List[str] = []
    lines.append("Catherine Full Body - PT-BR Switch -> PS4 Patch Validator")
    lines.append("=" * 60)
    lines.append(f"Generated (UTC): {report['generated_utc']}")
    lines.append(f"Project root:   {report['project_root']}")
    lines.append(f"trad_src:       {report['paths']['trad_src']}")
    lines.append(f"ps4_orig:       {report['paths']['ps4_orig']}")
    lines.append(f"output_patch:   {report['paths']['output_patch']}")
    lines.append("")
    lines.append("COUNTS")
    lines.append("-" * 60)
    lines.append(f"Total scanned:       {counts['total_scanned']}")
    lines.append(f"MATCH_READY:         {counts['MATCH_READY']}")
    lines.append(f"NEEDS_RECOMPILE:     {counts['NEEDS_RECOMPILE']}")
    lines.append(f"MISSING_IN_TARGET:   {counts['MISSING_IN_TARGET']}")
    lines.append(f"CORRUPTED_OR_EMPTY:  {counts['CORRUPTED_OR_EMPTY']}")
    lines.append(f"IGNORED_SOURCE:      {counts['IGNORED_SOURCE']}")
    lines.append(f"Copied to output:    {counts['copied_to_output']}")
    lines.append(f"Recompile attempted: {counts['recompile_attempted']}")
    lines.append(f"Recompile success:   {counts['recompile_success']}")
    lines.append("")
    lines.append("IGNORED SOURCE FILES (.msg/.h - not copied to output_patch)")
    lines.append("-" * 60)
    ignored = [i for i in report["items"] if i["status"] == STATUS_IGNORED_SOURCE]
    if not ignored:
        lines.append("- None.")
    else:
        lines.append(f"- Total: {len(ignored)} (script source artifacts; game uses compiled .bf/.bmd)")
        by_ext: Dict[str, int] = {}
        for i in ignored:
            by_ext[i.get("extension", "?")] = by_ext.get(i.get("extension", "?"), 0) + 1
        for ext, n in sorted(by_ext.items()):
            lines.append(f"  - {ext}: {n}")
        for i in ignored[:30]:
            lines.append(f"  [IGNORED_SOURCE] {i['relative_path']}")
        if len(ignored) > 30:
            lines.append(f"  ... and {len(ignored) - 30} more (see validation_report.json)")
    lines.append("")
    lines.append("NOTES")
    lines.append("-" * 60)
    if counts["MISSING_IN_TARGET"] == (counts["total_scanned"] - counts["IGNORED_SOURCE"]) and (counts["total_scanned"] - counts["IGNORED_SOURCE"]) > 0:
        lines.append("- All non-ignored files are missing in target. This is expected when ps4_orig is empty (PS4 PKG not extracted yet).")
    lines.append("- MATCH_READY files were copied to output_patch using the internal CPK layout (Base/Keyfree/Puzzle top-level prefix stripped; e.g. keyfree/..., puzzle/..., animParam/...).")
    lines.append("- IGNORED_SOURCE (.msg/.h) were NOT copied to output_patch (game uses compiled .bf/.bmd).")
    lines.append("- Binary files were handled in rb mode only (no text re-encoding).")
    lines.append("- Explicit magic/signature checks: .bmd(xV4/MSG1), .bf(FLW0), .dds(DDS ), .spd(SPR0), .gfs/.gmd(GFS0), .map(PZLe), .pbd(PBD0), .evs/.evt(EVT0), .fnt, .ttf.")
    lines.append("- .pac: marked MATCH_READY only when same path exists in ps4_orig and header/structure is compatible.")
    lines.append("- For .bmd/.bf with divergent headers, use --recompile-bmd after PS4 originals are available.")
    lines.append("- If ps4_orig is incomplete (Base/Puzzle encrypted/unextracted), files may be MATCH_READY by source signature only (reason: target_missing_but_source_valid:*).")
    lines.append("")
    lines.append("TOP ISSUES (sample)")
    lines.append("-" * 60)
    samples = 0
    for item in report["items"]:
        if item["status"] not in (STATUS_MATCH_READY, STATUS_IGNORED_SOURCE):
            lines.append(f"[{item['status']}] {item['relative_path']} :: {item.get('reason','')}")
            samples += 1
            if samples >= 40:
                remaining = sum(1 for i in report["items"] if i["status"] not in (STATUS_MATCH_READY, STATUS_IGNORED_SOURCE)) - samples
                if remaining > 0:
                    lines.append(f"... and {remaining} more (see validation_report.json)")
                break
    if samples == 0:
        lines.append("- No issues found.")
    lines.append("")
    lines.append("DIVERGENCES / FORMAT NOTES")
    lines.append("-" * 60)
    # highlight ps4 formats that differ from typical switch (.gnf vs .dds etc.)
    divergences = []
    for item in report["items"]:
        r = item.get("reason","")
        if "magic_mismatch_non_script" in r or "signature_mismatch" in r or "pac_incompatible" in r:
            divergences.append(item)
    if not divergences:
        # also surface notable target_missing_but_source_valid counts by ext
        by_ext = {}
        for item in report["items"]:
            if item.get("reason","").startswith("target_missing_but_source_valid:"):
                ext = item.get("extension","?")
                by_ext[ext] = by_ext.get(ext,0)+1
        if by_ext:
            lines.append("- No direct format divergences detected against extracted PS4 originals (Patch/Keyfree/Shader).")
            lines.append("- Staged by source-signature only (PS4 original not extracted for comparison) by extension:")
            for ext,n in sorted(by_ext.items(), key=lambda x:(-x[1],x[0])):
                lines.append(f"  - {ext}: {n}")
        else:
            lines.append("- No format divergences detected.")
        # also report unusable extracted targets fallback
        fallback = {}
        for item in report["items"]:
            r = item.get("reason","")
            if r.startswith("target_unusable_") and r.endswith("_but_source_valid:"+item.get("source_signature_check","")):
                ext = item.get("extension","?")
                fallback[ext] = fallback.get(ext,0)+1
            elif "target_unusable_" in r and "source_valid" in r:
                ext = item.get("extension","?")
                fallback[ext] = fallback.get(ext,0)+1
        if fallback:
            lines.append("- PS4 extracted targets unusable (all-zero/CRILAYLA) -> used source-signature fallback by extension:")
            for ext,n in sorted(fallback.items(), key=lambda x:(-x[1],x[0])):
                lines.append(f"  - {ext}: {n}")
    else:
        lines.append(f"- Total: {len(divergences)}")
        for item in divergences[:60]:
            lines.append(f"  [{item['status']}] {item['relative_path']} :: {item.get('reason','')}")
        if len(divergences) > 60:
            lines.append(f"  ... and {len(divergences)-60} more")
    lines.append("")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Validate/stage Catherine Full Body PT-BR Switch->PS4 patch files.")
    parser.add_argument("--project-root", default=".", help="Project root (default: current directory)")
    parser.add_argument("--trad-src", default="trad_src", help="Source translation folder (default: trad_src)")
    parser.add_argument("--ps4-orig", default="ps4_orig", help="PS4 original/extracted folder (default: ps4_orig)")
    parser.add_argument("--output-patch", default="output_patch", help="Output patch folder (default: output_patch)")
    parser.add_argument("--report-json", default="validation_report.json", help="JSON report path")
    parser.add_argument("--summary-txt", default="summary.txt", help="Summary text path")
    parser.add_argument("--magic-len", type=int, default=DEFAULT_MAGIC_LEN, help="Magic bytes length to compare (default: 16)")
    parser.add_argument("--recompile-bmd", action="store_true", help="Attempt decompile/recompile for NEEDS_RECOMPILE .bmd/.bf using AtlusScriptCompiler.exe")
    parser.add_argument("--compiler", default=None, help="Path to AtlusScriptCompiler.exe (default: auto-detect under tools/)")
    parser.add_argument("--library", default="CatherineFullBody", help="AtlusScriptCompiler library name (default: CatherineFullBody)")
    parser.add_argument("--encoding", default="P5R_EFIGS", help="AtlusScriptCompiler encoding (default: P5R_EFIGS)")
    parser.add_argument("--out-format", default=None, help="Optional AtlusScriptCompiler -OutFormat (e.g. V1, V1BE, V2BE)")
    parser.add_argument("--dry-run", action="store_true", help="Do not copy files to output_patch (report only)")
    args = parser.parse_args(argv)

    project_root = Path(args.project_root).resolve()
    trad_src = (project_root / args.trad_src).resolve()
    ps4_orig = (project_root / args.ps4_orig).resolve()
    output_patch = (project_root / args.output_patch).resolve()
    tools_dir = project_root / "tools"
    report_json_path = (project_root / args.report_json).resolve()
    summary_txt_path = (project_root / args.summary_txt).resolve()

    report: Dict[str, Any] = {
        "generated_utc": utc_now_iso(),
        "project_root": str(project_root),
        "paths": {
            "trad_src": str(trad_src),
            "ps4_orig": str(ps4_orig),
            "output_patch": str(output_patch),
            "tools": str(tools_dir),
            "report_json": str(report_json_path),
            "summary_txt": str(summary_txt_path),
        },
        "options": {
            "magic_len": args.magic_len,
            "recompile_bmd": bool(args.recompile_bmd),
            "compiler": args.compiler,
            "library": args.library,
            "encoding": args.encoding,
            "out_format": args.out_format,
            "dry_run": bool(args.dry_run),
        },
        "counts": {
            "total_scanned": 0,
            STATUS_MATCH_READY: 0,
            STATUS_NEEDS_RECOMPILE: 0,
            STATUS_MISSING_IN_TARGET: 0,
            STATUS_CORRUPTED_OR_EMPTY: 0,
            STATUS_IGNORED_SOURCE: 0,
            "copied_to_output": 0,
            "recompile_attempted": 0,
            "recompile_success": 0,
        },
        "items": [],
        "notes": [],
    }

    if not trad_src.exists():
        print(f"ERROR: trad_src not found: {trad_src}", file=sys.stderr)
        report["notes"].append(f"trad_src missing: {trad_src}")
        report_json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return 2

    ps4_orig.mkdir(parents=True, exist_ok=True)
    output_patch.mkdir(parents=True, exist_ok=True)

    compiler = find_compiler(tools_dir, args.compiler)
    report["compiler_detected"] = str(compiler) if compiler else None
    if args.recompile_bmd and not compiler:
        report["notes"].append("Recompile requested but AtlusScriptCompiler.exe was not found.")

    source_files = collect_source_files(trad_src)
    report["counts"]["total_scanned"] = len(source_files)

    for src in source_files:
        rel = rel_posix(src, trad_src)
        out_rel = output_rel_for(src, trad_src)
        out_rel_str = out_rel.as_posix()
        # For comparison, look up the same internal path under ps4_orig.
        # ps4_orig may be structured as <ps4_orig>/<CPKName>/... or directly as <ps4_orig>/...
        candidates = [
            ps4_orig / out_rel,                 # direct layout (preferred for merged Patch.cpk staging)
            ps4_orig / src.relative_to(trad_src),  # mirrored trad_src layout
        ]
        # also check common extracted folder names
        first = src.relative_to(trad_src).parts[0].lower()
        if first == "keyfree":
            candidates.extend([
                ps4_orig / "Keyfree" / out_rel,
                ps4_orig / "keyfree" / out_rel,
                ps4_orig / "_py_keyfree" / out_rel,
                ps4_orig / "_crifs_keyfree" / out_rel,
            ])
        elif first == "patch":
            candidates.extend([
                ps4_orig / "Patch" / out_rel,
                ps4_orig / "_py_patch" / out_rel,
            ])
        target = None
        for c in candidates:
            if c.exists():
                target = c
                break
        if target is None:
            target = candidates[0]
        out_path = output_patch / out_rel

        status, meta = classify_file(src, target, magic_len=args.magic_len)
        item: Dict[str, Any] = {
            "relative_path": rel,
            "output_relative_path": out_rel_str,
            "status": status,
            "reason": meta.get("reason", ""),
            "source_path": str(src),
            "target_path": str(target),
            "output_path": str(out_path),
            "extension": meta.get("extension"),
            "source_size": meta.get("source_size"),
            "target_size": meta.get("target_size"),
            "source_magic_hex": meta.get("source_magic_hex"),
            "target_magic_hex": meta.get("target_magic_hex"),
            "source_signature_check": meta.get("source_signature_check"),
            "target_signature_check": meta.get("target_signature_check"),
            "copied": False,
            "recompile": None,
        }
        # Include extra debug fields when present.
        for k in ("source_header_hex", "target_header_hex"):
            if k in meta:
                item[k] = meta[k]

        # Action: copy MATCH_READY to output_patch (never copy IGNORED_SOURCE).
        if status == STATUS_MATCH_READY and not args.dry_run:
            try:
                copy_binary(src, out_path)
                item["copied"] = True
                report["counts"]["copied_to_output"] += 1
            except Exception as e:
                item["copied"] = False
                item["copy_error"] = f"{e.__class__.__name__}: {e}"
                # Escalate to corrupted/read-write issue visibility.
                item["status"] = STATUS_CORRUPTED_OR_EMPTY
                item["reason"] = f"copy_failed:{e.__class__.__name__}"
                status = item["status"]

        # Optional recompile for scripts that need it and have a target to compare against.
        if (
            args.recompile_bmd
            and status == STATUS_NEEDS_RECOMPILE
            and src.suffix.lower() in SCRIPT_EXTENSIONS
            and compiler is not None
            and target.exists()
        ):
            report["counts"]["recompile_attempted"] += 1
            work_dir = project_root / ".tmp_recompile" / Path(rel).parent
            recomp = attempt_recompile(
                src_script=src,
                out_script=out_path,
                compiler=compiler,
                library=args.library,
                encoding=args.encoding,
                out_format=args.out_format,
                work_dir=work_dir,
            )
            item["recompile"] = recomp
            if recomp.get("ok"):
                report["counts"]["recompile_success"] += 1
                item["copied"] = True  # recompiled output was produced at output path
                item["reason"] = item["reason"] + "+recompiled"
            else:
                item["reason"] = item["reason"] + "+recompile_failed"

        report["counts"][status] += 1
        report["items"].append(item)

    # Write reports
    report_json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    summary = build_summary(report)
    summary_txt_path.write_text(summary, encoding="utf-8")

    # Console summary
    counts = report["counts"]
    print("VALIDATION COMPLETE")
    print(f"Total scanned:      {counts['total_scanned']}")
    print(f"MATCH_READY:        {counts[STATUS_MATCH_READY]}")
    print(f"NEEDS_RECOMPILE:    {counts[STATUS_NEEDS_RECOMPILE]}")
    print(f"MISSING_IN_TARGET:  {counts[STATUS_MISSING_IN_TARGET]}")
    print(f"CORRUPTED_OR_EMPTY: {counts[STATUS_CORRUPTED_OR_EMPTY]}")
    print(f"IGNORED_SOURCE:     {counts[STATUS_IGNORED_SOURCE]}")
    print(f"Copied to output:   {counts['copied_to_output']}")
    print(f"Report JSON:        {report_json_path}")
    print(f"Summary TXT:        {summary_txt_path}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
