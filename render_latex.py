"""CET-6 Banked Cloze LaTeX renderer.

Reads dataset/article_XX.json (produced by generate_data.py), bundles them into
5 Units of 10 articles each, and writes:
  output/questions/Unit_X_Questions.tex
  output/answers/Unit_X_Answers.tex

Run:
    source .venv/bin/activate
    python render_latex.py
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

from jinja2 import Environment, StrictUndefined

ROOT = Path(__file__).resolve().parent
DATASET_DIR = ROOT / "dataset"
QUESTIONS_DIR = ROOT / "output" / "questions"
ANSWERS_DIR = ROOT / "output" / "answers"

ARTICLES_PER_UNIT = 10
TOTAL_ARTICLES = 50


# ---------- LaTeX escaping ----------

# Order matters: backslash must be first so we don't double-escape what we insert later.
_LATEX_ESCAPES = [
    ("\\", r"\textbackslash{}"),
    ("&", r"\&"),
    ("%", r"\%"),
    ("$", r"\$"),
    ("#", r"\#"),
    ("_", r"\_"),
    ("{", r"\{"),
    ("}", r"\}"),
    ("~", r"\textasciitilde{}"),
    ("^", r"\textasciicircum{}"),
]


def escape_latex(text: str) -> str:
    for raw, repl in _LATEX_ESCAPES:
        text = text.replace(raw, repl)
    return text


_PLACEHOLDER_RE = re.compile(r"\[(\d{2})\]")


def render_article_body(article: str) -> str:
    """Escape special chars then convert [NN] placeholders to \\blank{NN}.

    Placeholders are escaped to [NN] verbatim, then swapped to \\blank{NN}.
    Paragraph breaks (blank lines) are converted to LaTeX paragraph breaks
    using an empty line + \\noindent style for visual spacing.
    """
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", article.strip()) if p.strip()]
    rendered: list[str] = []
    for p in paragraphs:
        body = escape_latex(p)
        # Collapse internal newlines inside a paragraph to spaces.
        body = re.sub(r"\s*\n\s*", " ", body)
        body = _PLACEHOLDER_RE.sub(lambda m: r"\blank{" + m.group(1) + "}", body)
        rendered.append("\\noindent\n" + body)
    return "\n\n\\vspace{0.5em}\n\n".join(rendered)


def render_options_rows(options: dict[str, str]) -> list[tuple[str, str, str, str]]:
    """Return a list of rows for the 2-column tabular of options A..O.

    Example output (8 rows):
        [("A", "aesthetic", "I", "infringement"),
         ("B", "chronic",   "J", "intrigued"),
         ...
         ("H", "incidentally", "", "")]
    """
    letters = [chr(ord("A") + i) for i in range(15)]
    left = letters[:8]   # A-H
    right = letters[8:]  # I-O (7 letters)
    rows: list[tuple[str, str, str, str]] = []
    for i, l in enumerate(left):
        r = right[i] if i < len(right) else ""
        rows.append((
            l,
            escape_latex(options[l]),
            r,
            escape_latex(options[r]) if r else "",
        ))
    return rows


# ---------- Jinja2 environment with LaTeX-friendly delimiters ----------

env = Environment(
    block_start_string="((*",
    block_end_string="*))",
    variable_start_string="(((",
    variable_end_string=")))",
    comment_start_string="((=",
    comment_end_string="=))",
    trim_blocks=True,
    lstrip_blocks=True,
    undefined=StrictUndefined,
    autoescape=False,
)


QUESTIONS_TEMPLATE = env.from_string(r"""\documentclass[12pt]{article}

\usepackage[margin=1in]{geometry}
\usepackage{fontspec}
\usepackage{xeCJK}
\usepackage{setspace}
\usepackage{array}
\usepackage{enumitem}
\usepackage{framed}
\usepackage{titlesec}

\setmainfont{Times New Roman}
\setCJKmainfont{Noto Serif CJK SC}
\setstretch{1.25}

\newcommand{\blank}[1]{\underline{\makebox[1.2cm][c]{#1}}}

\titleformat{\section}{\Large\bfseries}{\thesection.}{0.6em}{}

\begin{document}

\begin{center}
{\LARGE\bfseries Unit ((( unit_index ))) \quad CET-6 Banked Cloze Practice}\\[0.5em]
{\large Section A \quad Reading Comprehension (10 passages)}
\end{center}

\vspace{1em}

((* for art in articles *))
\section*{Passage ((( art.number ))). ((( art.title )))}

(((  art.body )))

\vspace{1em}

\begin{framed}
\begin{tabular}{p{0.45\textwidth} p{0.45\textwidth}}
((* for row in art.option_rows *))
((( row.0 )))) ((( row.1 )))((* if row.2 *)) & ((( row.2 )))) ((( row.3 )))((* else *)) & ((* endif *)) \\
((* endfor *))
\end{tabular}
\end{framed}

\clearpage
((* endfor *))

\end{document}
""")


ANSWERS_TEMPLATE = env.from_string(r"""\documentclass[12pt]{article}

\usepackage[margin=1in]{geometry}
\usepackage{fontspec}
\usepackage{xeCJK}
\usepackage{setspace}
\usepackage{array}
\usepackage{enumitem}
\usepackage{framed}
\usepackage{titlesec}

\setmainfont{Times New Roman}
\setCJKmainfont{Noto Serif CJK SC}
\setstretch{1.25}

\titleformat{\section}{\Large\bfseries}{\thesection.}{0.6em}{}

\begin{document}

\begin{center}
{\LARGE\bfseries Unit ((( unit_index ))) \quad Answer Key \& Explanations}
\end{center}

\vspace{1em}

((* for art in articles *))
\section*{Passage ((( art.number ))). ((( art.title )))}

\noindent\textbf{Answers:}\\
\begin{tabular}{l l l l l}
((* for chunk in art.answer_rows *))
((* for cell in chunk *))((( cell ))) ((* if not loop.last *)) & ((* endif *))((* endfor *)) \\
((* endfor *))
\end{tabular}

\vspace{0.8em}

\noindent\textbf{Explanations:}
\begin{itemize}[leftmargin=2em,itemsep=0.3em]
((* for item in art.explanation_items *))
\item \textbf{[((( item.number )))]} \textbf{((( item.letter ))). ((( item.word )))} —— ((( item.explanation )))
((* endfor *))
\end{itemize}

\vspace{1em}
\hrule
\vspace{1em}
((* endfor *))

\end{document}
""")


def load_articles() -> list[dict]:
    """Load article_01.json .. article_50.json. Skip missing with a warning."""
    articles: list[dict] = []
    missing: list[int] = []
    for i in range(1, TOTAL_ARTICLES + 1):
        p = DATASET_DIR / f"article_{i:02d}.json"
        if not p.exists():
            missing.append(i)
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except json.JSONDecodeError as e:
            print(f"WARNING: article_{i:02d}.json is malformed ({e}); skipping.", file=sys.stderr)
            missing.append(i)
            continue
        data["_index"] = i
        articles.append(data)
    if missing:
        print(f"WARNING: {len(missing)} article(s) missing/invalid: {missing}", file=sys.stderr)
    return articles


def build_question_view(art: dict) -> dict:
    options = art["options"]
    return {
        "number": art["_index"],
        "title": escape_latex(art["title"]),
        "body": render_article_body(art["article"]),
        "option_rows": render_options_rows(options),
    }


def build_answer_view(art: dict) -> dict:
    answers = art["answers"]
    options = art["options"]
    explanations = art["explanations"]

    # Format "26: J (intrigued)" style cells, 5 per row → 2 rows of 5.
    cells: list[str] = []
    for n in range(26, 36):
        letter = answers[str(n)]
        word = options[letter]
        cells.append(f"\\textbf{{{n}}}. {letter} ({escape_latex(word)})")
    answer_rows = [cells[:5], cells[5:]]

    explanation_items = []
    for n in range(26, 36):
        letter = answers[str(n)]
        explanation_items.append({
            "number": str(n),
            "letter": letter,
            "word": escape_latex(options[letter]),
            "explanation": escape_latex(explanations[str(n)]),
        })

    return {
        "number": art["_index"],
        "title": escape_latex(art["title"]),
        "answer_rows": answer_rows,
        "explanation_items": explanation_items,
    }


def main() -> int:
    QUESTIONS_DIR.mkdir(parents=True, exist_ok=True)
    ANSWERS_DIR.mkdir(parents=True, exist_ok=True)

    articles = load_articles()
    if not articles:
        print("No articles found in dataset/. Run generate_data.py first.", file=sys.stderr)
        return 1

    # Group by original index → unit number (1..5).
    units: dict[int, list[dict]] = {u: [] for u in range(1, 6)}
    for art in articles:
        unit = (art["_index"] - 1) // ARTICLES_PER_UNIT + 1
        units[unit].append(art)

    for unit_index, unit_articles in units.items():
        if not unit_articles:
            print(f"Unit {unit_index}: no articles, skipping.")
            continue

        q_view = [build_question_view(a) for a in unit_articles]
        a_view = [build_answer_view(a) for a in unit_articles]

        q_tex = QUESTIONS_TEMPLATE.render(unit_index=unit_index, articles=q_view)
        a_tex = ANSWERS_TEMPLATE.render(unit_index=unit_index, articles=a_view)

        q_path = QUESTIONS_DIR / f"Unit_{unit_index}_Questions.tex"
        a_path = ANSWERS_DIR / f"Unit_{unit_index}_Answers.tex"
        q_path.write_text(q_tex, encoding="utf-8")
        a_path.write_text(a_tex, encoding="utf-8")
        print(f"Unit {unit_index}: {len(unit_articles)} passages → {q_path.name}, {a_path.name}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
