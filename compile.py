"""Render and compile CET-6 LaTeX outputs.

By default this script:
1. runs render_latex.py to refresh the .tex sources
2. compiles every Unit_*.tex in output/questions and output/answers

Usage:
    source .venv/bin/activate
    python compile.py
    python compile.py --skip-render
    python compile.py --section questions --unit 2
    python compile.py --engine xelatex
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RENDER_SCRIPT = ROOT / "render_latex.py"
QUESTIONS_DIR = ROOT / "output" / "questions"
ANSWERS_DIR = ROOT / "output" / "answers"

ENGINE_CANDIDATES = {
    "latexmk": [
        "latexmk",
        "/Library/TeX/texbin/latexmk",
    ],
    "xelatex": [
        "xelatex",
        "/Library/TeX/texbin/xelatex",
    ],
    "tectonic": [
        "tectonic",
        "/opt/homebrew/bin/tectonic",
        "/usr/local/bin/tectonic",
    ],
}


def _expand_candidates(name: str) -> list[str]:
    candidates = list(ENGINE_CANDIDATES[name])
    tinytex_bin = Path.home() / "Library" / "TinyTeX" / "bin"
    if tinytex_bin.exists():
        candidates.extend(str(p) for p in tinytex_bin.glob(f"*/{name}"))
    return candidates


def find_engine(preferred: str) -> tuple[str, str]:
    search_order = [preferred] if preferred != "auto" else ["latexmk", "xelatex", "tectonic"]
    for engine in search_order:
        for candidate in _expand_candidates(engine):
            resolved = shutil.which(candidate) if "/" not in candidate else candidate
            if resolved and Path(resolved).exists():
                return engine, str(Path(resolved))
    raise SystemExit(
        "No LaTeX engine found. Tried latexmk/xelatex/tectonic in PATH, /Library/TeX/texbin, "
        "and ~/Library/TinyTeX/bin/*/. If TinyTeX is installed, ensure its bin directory is on PATH."
    )


def run_render() -> None:
    result = subprocess.run(
        [sys.executable, str(RENDER_SCRIPT)],
        cwd=ROOT,
        text=True,
    )
    if result.returncode != 0:
        raise SystemExit(result.returncode)


def collect_tex_files(section: str, unit: int | None) -> list[Path]:
    files: list[Path] = []
    if section in {"all", "questions"}:
        files.extend(sorted(QUESTIONS_DIR.glob("Unit_*_Questions.tex")))
    if section in {"all", "answers"}:
        files.extend(sorted(ANSWERS_DIR.glob("Unit_*_Answers.tex")))
    if unit is not None:
        prefix = f"Unit_{unit}_"
        files = [p for p in files if p.name.startswith(prefix)]
    return files


def build_command(engine: str, executable: str, tex_file: Path) -> list[str]:
    if engine == "latexmk":
        return [
            executable,
            "-xelatex",
            "-interaction=nonstopmode",
            "-halt-on-error",
            "-file-line-error",
            tex_file.name,
        ]
    if engine == "xelatex":
        return [
            executable,
            "-interaction=nonstopmode",
            "-halt-on-error",
            "-file-line-error",
            tex_file.name,
        ]
    if engine == "tectonic":
        return [
            executable,
            "--keep-logs",
            tex_file.name,
        ]
    raise ValueError(f"Unsupported engine: {engine}")


def format_failure_output(output: str, limit: int = 40) -> str:
    lines = output.strip().splitlines()
    tail = lines[-limit:] if len(lines) > limit else lines
    return "\n".join(tail)


def build_diagnostics(engine: str, output: str) -> list[str]:
    hints: list[str] = []

    missing_pkg = re.search(r"LaTeX Error: File `([^`]+\.sty)' not found", output)
    if missing_pkg:
        pkg_file = missing_pkg.group(1)
        pkg_name = pkg_file.removesuffix(".sty")
        hints.append(
            f"Missing LaTeX package: {pkg_file}. If you use TinyTeX/TeX Live, try: tlmgr install {pkg_name}"
        )
        if pkg_name == "xeCJK":
            hints.append("This template needs Chinese XeLaTeX support. A practical install set is: tlmgr install xecjk ctex fontspec")

    if "fontspec Error" in output or "The font" in output:
        missing_font = re.search(r'The font "([^"]+)" cannot be found', output)
        if missing_font:
            font_name = missing_font.group(1)
            hints.append(f"Missing system font: {font_name}. Install it or change the font setting in render_latex.py.")
        if "Times New Roman" in output:
            hints.append("Times New Roman is configured as the English font. If unavailable, change \\setmainfont in render_latex.py.")
        if "Songti SC" in output:
            hints.append("Songti SC is configured as the Chinese font. If unavailable, change \\setCJKmainfont in render_latex.py.")
        if "cannot be found" in output or "not found" in output:
            hints.append("fontspec could not resolve one of the configured fonts. Verify the two font names in the template exactly match installed system fonts.")

    if engine == "tectonic" and "xeCJK" in output:
        hints.append("If Tectonic struggles with xeCJK/font discovery, try --engine xelatex for this project.")

    if "Undefined control sequence" in output:
        hints.append("An undefined control sequence usually means a missing package or a LaTeX command mismatch in the generated .tex.")

    file_line_matches = re.findall(r"(\./[^:\n]+\.tex):(\d+):", output)
    for path, line in file_line_matches[:3]:
        hints.append(f"Jump to {path}:{line} to inspect the first reported LaTeX error location.")

    # De-duplicate while preserving order.
    seen: set[str] = set()
    deduped: list[str] = []
    for hint in hints:
        if hint not in seen:
            deduped.append(hint)
            seen.add(hint)
    return deduped


def compile_tex_file(engine: str, executable: str, tex_file: Path) -> tuple[bool, str]:
    command = build_command(engine, executable, tex_file)
    result = subprocess.run(
        command,
        cwd=tex_file.parent,
        text=True,
        capture_output=True,
    )
    combined_output = (result.stdout or "") + ("\n" + result.stderr if result.stderr else "")
    if result.returncode == 0:
        return True, combined_output
    return False, combined_output


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render and compile CET-6 LaTeX outputs.")
    parser.add_argument(
        "--skip-render",
        action="store_true",
        help="Compile existing .tex files without re-running render_latex.py.",
    )
    parser.add_argument(
        "--section",
        choices=["all", "questions", "answers"],
        default="all",
        help="Choose which outputs to compile.",
    )
    parser.add_argument(
        "--unit",
        type=int,
        choices=range(1, 6),
        help="Compile only a specific unit (1-5).",
    )
    parser.add_argument(
        "--engine",
        choices=["auto", "latexmk", "xelatex", "tectonic"],
        default="auto",
        help="Select the LaTeX engine explicitly.",
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()

    if not args.skip_render:
        print("Refreshing LaTeX sources with render_latex.py ...")
        run_render()

    tex_files = collect_tex_files(args.section, args.unit)
    if not tex_files:
        print("No .tex files found to compile.", file=sys.stderr)
        return 1

    engine, executable = find_engine(args.engine)
    print(f"Using {engine}: {executable}")

    failures: list[Path] = []
    for tex_file in tex_files:
        print(f"Compiling {tex_file.relative_to(ROOT)} ...")
        ok, output = compile_tex_file(engine, executable, tex_file)
        if ok:
            pdf_path = tex_file.with_suffix(".pdf")
            print(f"  OK -> {pdf_path.relative_to(ROOT)}")
            continue
        failures.append(tex_file)
        print(f"  FAILED -> {tex_file.relative_to(ROOT)}", file=sys.stderr)
        rendered = format_failure_output(output)
        if rendered:
            print(rendered, file=sys.stderr)
        diagnostics = build_diagnostics(engine, output)
        if diagnostics:
            print("Hints:", file=sys.stderr)
            for hint in diagnostics:
                print(f"- {hint}", file=sys.stderr)

    print(f"Done. success={len(tex_files) - len(failures)}, failed={len(failures)}")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
