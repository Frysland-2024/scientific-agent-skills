#!/usr/bin/env python3
"""Minimal deterministic CLI wrapper for AI4science Scientific Writing & Visualization Toolkit."""
import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

BASE = Path(os.environ.get("AI4SCIENCE_TOOLKIT_ROOT", r"E:\Environments\tools\scientific_toolkit"))
VENV_PY = Path(os.environ.get("AI4SCIENCE_PYTHON", sys.executable))
VENV_BIN = VENV_PY.parent
PERL_EXE = Path(r"C:\Program Files\Git\usr\bin\perl.exe")

EXTRA_PATHS = [
    str(VENV_BIN),
    str(PERL_EXE.parent),
    str(BASE / "bin" / "TinyTeX" / "bin" / "windows"),
    str(BASE / "bin" / "autoillustrate" / "node_modules" / ".bin"),
    r"C:\Program Files\Inkscape\bin",
    os.path.expandvars(r"%LOCALAPPDATA%\Programs\draw.io"),
    os.path.expandvars(r"%LOCALAPPDATA%\Pandoc"),
    r"C:\Program Files\Quarto\bin",
    os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\WinGet\Links"),
]


def get_env():
    env = os.environ.copy()
    env["PATH"] = ";".join([p for p in EXTRA_PATHS if Path(p).exists()]) + ";" + env.get("PATH", "")
    env["NLTK_DATA"] = str(BASE / "cache" / "nltk_data")
    env["PYTHONUTF8"] = "1"
    env.setdefault("LANG", "en_US")
    return env


def cmd_status(_args):
    reg_path = BASE / "TOOL_REGISTRY.json"
    live_registry = reg_path.exists()
    if not live_registry:
        reg_path = Path(__file__).resolve().parents[1] / "references" / "TOOL_REGISTRY.json"
    if not reg_path.exists():
        print("TOOL_REGISTRY.json not found.")
        return 1
    data = json.loads(reg_path.read_text(encoding="utf-8"))
    counts = {}
    entries = data.get("tools", []) + data.get("bonus_installed_tools", [])
    for item in entries:
        s = item.get("status", "UNKNOWN")
        counts[s] = counts.get(s, 0) + 1
    functional = {}
    for item in entries:
        st = item.get("last_functional_test_20261227", {}).get("status", "NOT_TESTED")
        functional[st] = functional.get(st, 0) + 1
    print(json.dumps({"total": len(entries), "registry_origin": "local registry" if live_registry else "bundled snapshot; not a host availability check", "by_status": counts, "latest_functional_test": functional}, indent=2))
    return 0


def run_step(name, argv, env):
    """Print real command status; never replace a failed child exit with success."""
    print(f"=== {name} ===", flush=True)
    try:
        rc = subprocess.run([str(x) for x in argv], env=env).returncode
    except OSError as exc:
        print(f"{name}: {exc}", file=sys.stderr)
        rc = 2
    print(f"{name}: exit={rc}", flush=True)
    return rc


def cmd_lint(args):
    env = get_env()
    target = Path(args.file).resolve()
    if not target.is_file():
        print(f"Input not found: {target}", file=sys.stderr)
        return 2
    if args.pdf and not Path(args.pdf).is_file():
        print(f"Rendered PDF not found: {args.pdf}", file=sys.stderr)
        return 2
    codes = []
    vale = shutil.which("vale", path=env["PATH"])
    if vale:
        codes.append(run_step("Vale", [vale, "--config", BASE / "config" / ".vale.ini", target], env))
    else:
        print("Vale unavailable", file=sys.stderr); codes.append(2)
    # LanguageCheck requires both a plain-text manuscript and its rendered PDF.
    # Do not fabricate a PDF or silently call the program with one argument.
    if args.pdf:
        pdf = Path(args.pdf).resolve()
        lc = BASE / "repos" / "languagecheck" / "languagecheck.py"
        report_dir = Path(args.report_dir).resolve() if args.report_dir else target.parent / (target.stem + "_lint")
        report_dir.mkdir(parents=True, exist_ok=True)
        plain = report_dir / (target.stem + "_prose.txt")
        report = Path(str(plain) + "_index.html")
        previous = report.stat().st_mtime_ns if report.exists() else None
        if not lc.is_file():
            print("LanguageCheck unavailable", file=sys.stderr); codes.append(2)
        else:
            if target.suffix.lower() == ".txt":
                if target != plain:
                    shutil.copy2(target, plain)
                rc = 0
            else:
                pandoc = shutil.which("pandoc", path=env["PATH"])
                if pandoc:
                    rc = run_step("Pandoc plain-text extraction", [pandoc, target, "-t", "plain", "-o", plain], env)
                else:
                    print("Pandoc unavailable for text extraction", file=sys.stderr); rc = 2
            if rc == 0 and plain.is_file():
                rc = run_step("LanguageCheck", [VENV_PY, lc, plain, pdf], env)
                if rc == 0:
                    if not report.exists() or report.stat().st_mtime_ns == previous:
                        print("LanguageCheck did not produce a fresh HTML index", file=sys.stderr); rc = 2
                    else:
                        print(f"LanguageCheck report: {report} (inspect optional spelling/visualisation warnings)")
            else:
                rc = rc or 2
            codes.append(rc)
    else:
        print("LanguageCheck: SKIPPED (provide --pdf with the actual rendered manuscript; Vale/rumdl still run)")
    if target.suffix.lower() == ".md":
        rumdl = shutil.which("rumdl", path=env["PATH"])
        if rumdl:
            cmd = [rumdl, "check"]
            if args.allow_long_lines:
                cmd += ["--disable", "MD013"]
            codes.append(run_step("rumdl", cmd + [target], env))
        else:
            print("rumdl unavailable", file=sys.stderr); codes.append(2)
    return next((rc for rc in codes if rc != 0), 0)


def cmd_diff(args):
    env = get_env()
    ld = BASE / "bin" / "TinyTeX" / "bin" / "windows" / "latexdiff.exe"
    old, new, output = (Path(p).resolve() for p in (args.old, args.new, args.output))
    if not ld.is_file() or not old.is_file() or not new.is_file() or output in (old, new):
        print("latexdiff/input missing or output would overwrite a source", file=sys.stderr)
        return 2
    res = subprocess.run([str(ld), str(old), str(new)], env=env, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.stderr:
        print(res.stderr, file=sys.stderr)
    if res.returncode != 0 or not res.stdout.strip():
        return res.returncode or 2
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(res.stdout, encoding="utf-8")
    print(f"Wrote diff to {output} ({len(res.stdout)} chars)")
    return 0


def cmd_check_refs(args):
    # Public bibliography only. No LLM provider is passed; v3.1.23 defaults to
    # metadata lookup without an LLM. Do not send unpublished manuscript text.
    env = get_env()
    source, output = (Path(p).resolve() for p in (args.bib, args.output))
    exe = VENV_BIN / "academic-refchecker.exe"
    if not exe.is_file() or not source.is_file() or source.suffix.lower() != ".bib" or source == output:
        print("Provide a public bibliography (.bib) and a separate output JSON path", file=sys.stderr)
        return 2
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="refchecker_", dir=output.parent) as td:
        report = Path(td) / "report.json"
        rc = run_step("RefChecker (default non-LLM, public metadata)", [exe, "--paper", source, "--report-file", report, "--report-format", "json"], env)
        if rc != 0 or not report.is_file():
            return rc or 2
        data = json.loads(report.read_text(encoding="utf-8-sig"))
        report.replace(output)
    summary = data.get("summary", {})
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    # An executed checker can still report unverified or erroneous references.
    if not summary.get("total_references_processed"):
        print("No references processed", file=sys.stderr); return 2
    return 1 if summary.get("total_errors_found", 0) or summary.get("total_unverified_refs", 0) else 0


def cmd_parse_pdf(args):
    import pymupdf4llm
    md = pymupdf4llm.to_markdown(args.pdf)
    Path(args.output).write_text(md, encoding="utf-8")
    print(f"Parsed {args.pdf} -> {args.output} ({len(md)} chars)")
    return 0


def cmd_render(args):
    """Compile Markdown -> relative-media Typst source -> PDF without Windows drive-path errors."""
    source, output = Path(args.file).resolve(), Path(args.output).resolve()
    if not source.is_file() or source == output or output.suffix.lower() != ".pdf":
        print("Provide a Markdown source and separate PDF output", file=sys.stderr); return 2
    env = get_env()
    pandoc, typst = (shutil.which(x, path=env["PATH"]) for x in ("pandoc", "typst"))
    if not pandoc or not typst:
        print("Pandoc/Typst unavailable", file=sys.stderr); return 2
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="render_", dir=output.parent) as td:
        cmd = [pandoc, str(source), "--standalone", "-t", "typst", "--resource-path", str(source.parent), "--extract-media=media", "-V", "papersize=a4", "-V", "fontsize=10pt", "-o", "paper.typ"]
        if args.bibliography:
            cmd += ["--citeproc", "--bibliography", str(Path(args.bibliography).resolve())]
        if args.csl:
            cmd += ["--csl", str(Path(args.csl).resolve())]
        rc = subprocess.run(cmd, cwd=td, env=env).returncode
        if rc: return rc
        rc = subprocess.run([typst, "compile", "--root", td, "paper.typ", "paper.pdf"], cwd=td, env=env).returncode
        if rc or not (Path(td) / "paper.pdf").is_file(): return rc or 2
        (Path(td) / "paper.pdf").replace(output)
    print(f"Rendered {output}")
    return 0


def main():
    p = argparse.ArgumentParser(description="AI4science Scientific Writing & Visualization Toolkit CLI")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status", help="Show TOOL_REGISTRY.json summary")

    p_lint = sub.add_parser("lint", help="Run Vale + LanguageCheck + rumdl on a text/markdown file")
    p_lint.add_argument("file")
    p_lint.add_argument("--pdf", help="Actual rendered PDF; enables LanguageCheck")
    p_lint.add_argument("--report-dir", help="Location for LanguageCheck HTML report (default: manuscript_lint)")
    p_lint.add_argument("--allow-long-lines", action="store_true", help="Disable only rumdl MD013 when equations/captions require long lines")

    p_diff = sub.add_parser("diff", help="Run installed TinyTeX latexdiff between two .tex files")
    p_diff.add_argument("old")
    p_diff.add_argument("new")
    p_diff.add_argument("-o", "--output", required=True)

    p_ref = sub.add_parser("check-refs", help="Verify a PUBLIC .bib using default non-LLM metadata lookup")
    p_ref.add_argument("bib")
    p_ref.add_argument("-o", "--output", required=True)

    p_pdf = sub.add_parser("parse-pdf", help="Parse a PDF to Markdown via pymupdf4llm")
    p_pdf.add_argument("pdf")
    p_pdf.add_argument("-o", "--output", required=True)

    p_render = sub.add_parser("render", help="Render Markdown with images through two-stage Pandoc/Typst")
    p_render.add_argument("file")
    p_render.add_argument("-o", "--output", required=True)
    p_render.add_argument("--bibliography")
    p_render.add_argument("--csl")

    args = p.parse_args()
    return {"status": cmd_status, "lint": cmd_lint, "diff": cmd_diff, "check-refs": cmd_check_refs, "parse-pdf": cmd_parse_pdf, "render": cmd_render}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
