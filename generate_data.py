"""CET-6 Banked Cloze data generator.

Reads CET-6 vocabulary from resources/words.txt, samples 30 candidate words
balanced across parts of speech, asks an LLM to choose 15 of them (10 answers
+ 5 distractors) and write a 400-word article with [26]-[35] blanks, then
saves each result as dataset/article_XX.json. Designed for crash safety: each
article is one isolated API call, every success is written to disk
immediately, and the script skips files that already exist on re-run.

Run:
    source .venv/bin/activate
    python generate_data.py
"""

from __future__ import annotations

import json
import random
import re
import sys
import time
from pathlib import Path
from typing import Iterable

import openai
from openai import OpenAI
from tqdm import tqdm

try:
    from llm_config import API_KEY, BASE_URL, MODEL
except ImportError as exc:
    raise SystemExit(
        "Missing llm_config.py. Copy llm_config.example.py to llm_config.py and fill in your API settings."
    ) from exc

ROOT = Path(__file__).resolve().parent
WORDS_FILE = ROOT / "resources" / "words.txt"
DATASET_DIR = ROOT / "dataset"

TOTAL_ARTICLES = 50
ANSWER_WORDS_PER_ARTICLE = 10
DISTRACTORS_PER_ARTICLE = 5
OPTIONS_PER_ARTICLE = ANSWER_WORDS_PER_ARTICLE + DISTRACTORS_PER_ARTICLE  # 15
CANDIDATES_PER_ARTICLE = 30  # twice the option slots; LLM picks the most natural 15

# POS mix for the 30 candidates we hand to the LLM (kept roughly proportional to the
# real CET-6 answer distribution so each part of speech is represented).
CANDIDATE_POS_QUOTA = {"noun": 12, "verb": 9, "adj": 6, "adv": 3}
MAX_ATTEMPTS_PER_ARTICLE = 3
BASE_RETRY_DELAY_SECONDS = 1.0

def is_retryable_error(exc: Exception) -> bool:
    if isinstance(exc, ValueError):
        return True
    if isinstance(exc, json.JSONDecodeError):
        return True
    if isinstance(exc, (openai.APIConnectionError, openai.APITimeoutError,
                        openai.RateLimitError, openai.InternalServerError,
                        openai.ConflictError)):
        return True
    if isinstance(exc, openai.APIStatusError) and getattr(exc, "status_code", None) in {408, 409, 429, 500, 502, 503, 504}:
        return True
    return False


def retry_delay_seconds(attempt: int) -> float:
    return BASE_RETRY_DELAY_SECONDS * (2 ** (attempt - 1))


def load_words() -> dict[str, list[str]]:
    """Return {pos_category: [word, ...]} from words.txt.

    Categories: noun, verb, adj, adv. Words mapped to multiple categories
    (e.g. n&v.) are added to each. Unknown POS markers are skipped.
    """
    buckets: dict[str, set[str]] = {"noun": set(), "verb": set(), "adj": set(), "adv": set()}

    with WORDS_FILE.open(encoding="utf-8") as f:
        for raw in f:
            line = raw.strip()
            if not line:
                continue
            parts = re.split(r"\s+", line, maxsplit=1)
            if len(parts) != 2:
                continue
            word, rest = parts[0].strip(), parts[1].strip()
            # Skip obvious non-single-word entries.
            if not re.fullmatch(r"[A-Za-z][A-Za-z\-']*", word):
                continue
            pos_token = rest.split(" ", 1)[0].rstrip(".").lower()

            def add(category: str) -> None:
                buckets[category].add(word.lower())

            if pos_token in {"n"}:
                add("noun")
            elif pos_token in {"v", "vt", "vi"}:
                add("verb")
            elif pos_token == "adj":
                add("adj")
            elif pos_token == "adv":
                add("adv")
            elif pos_token == "n&v" or pos_token == "n&vt" or pos_token == "n&vi":
                add("noun"); add("verb")
            elif pos_token == "adj&adv":
                add("adj"); add("adv")
            # prep./conj./int./pron. → ignored

    return {k: sorted(v) for k, v in buckets.items()}


def _sample_by_quota(buckets: dict[str, list[str]], quota_map: dict[str, int],
                     exclude: set[str], rng: random.Random) -> list[str]:
    picked: list[str] = []
    for category, quota in quota_map.items():
        pool = [w for w in buckets[category] if w not in exclude]
        if len(pool) < quota:
            raise RuntimeError(f"Not enough words in category {category!r}: have {len(pool)}, need {quota}")
        chosen = rng.sample(pool, quota)
        picked.extend(chosen)
        exclude.update(chosen)
    return picked


def sample_candidate_words(buckets: dict[str, list[str]], rng: random.Random) -> list[str]:
    """Sample 30 distinct CET-6 candidate words honoring CANDIDATE_POS_QUOTA.

    The LLM picks 15 of these (10 answers + 5 distractors) for each passage. Twice the
    needed budget gives the LLM room to discard awkward words so the article reads
    naturally instead of being twisted to fit a fixed set.
    """
    seen: set[str] = set()
    picked = _sample_by_quota(buckets, CANDIDATE_POS_QUOTA, seen, rng)
    assert len(picked) == CANDIDATES_PER_ARTICLE
    return picked


SYSTEM_PROMPT = """You are an experienced CET-6 (College English Test Band 6) item writer.
You produce Section A "Banked Cloze" reading-comprehension passages that match the official
CET-6 difficulty, register, and style. Your output is always a single strict JSON object —
no markdown fences, no prose outside the JSON.
"""

USER_PROMPT_TEMPLATE = """Write ONE CET-6 banked-cloze passage following these requirements.

CANDIDATE WORDS — 30 CET-6 vocabulary items (dictionary forms). You have FULL DISCRETION
to pick:
  - 10 of them as ANSWER words (one per blank in the passage), AND
  - 5 of them as DISTRACTOR words (appear in the options bank but NOT in the article).
The remaining 15 candidates you do not pick are simply discarded — do not list them.
Pick the combination that yields the most natural, coherent, grammatically clean passage.
If a candidate would force awkward phrasing, drop it.

Candidates:
{candidate_words}

PASSAGE:
- About 400 words, 4-6 paragraphs, coherent and topical (real-world themes: science,
  environment, education, society, technology, culture — whatever fits your chosen
  answer words best).
- Insert exactly 10 numbered blanks labeled `[26]`, `[27]`, … `[35]` in reading order.
- Each chosen answer word fills exactly one blank; each blank is filled by exactly one
  answer word.
- Inflection is allowed at the answer point (plural for nouns, tense/agreement for verbs,
  comparative for adjectives) — but the options list MUST show the dictionary form from
  the candidates above.

OUTPUT — return strict JSON with EXACTLY these keys (no extra keys, no commentary):
{{
  "title": "string, short English title for the passage",
  "article": "string, the full passage containing [26]..[35] placeholders inline",
  "options": {{ "A": "word", "B": "word", ..., "O": "word" }},   // 15 entries total
  "answers": {{ "26": "X", "27": "Y", ..., "35": "Z" }},          // each value is one of A-O
  "explanations": {{
      "26": "Chinese explanation: why this option fits — word meaning, part of speech, grammatical role, context clue",
      "27": "…", "28": "…", "29": "…", "30": "…",
      "31": "…", "32": "…", "33": "…", "34": "…", "35": "…"
  }}
}}

Rules:
- Every word in "options" MUST come from the candidate list above (dictionary form, exact
  spelling). Do NOT invent words.
- "options" has exactly 15 entries (10 answers + 5 distractors), keyed A-O in any order
  you like — alphabetical sorting is NOT required.
- The 10 entries of "answers" MUST use 10 DISTINCT letters from A-O. The 5 unused letters
  correspond to the distractors.
- Distractor words MUST NOT appear anywhere in the article body (not even inflected). They
  exist only to mislead the test taker.
- In "article", use only the placeholders [26]..[35] for blanks — do NOT write the answer
  words inline next to the blanks.
- Keep the article in clean ASCII English. Avoid LaTeX commands and avoid backslashes.
- Explanations are written in Simplified Chinese, 1-2 sentences each.
"""


def build_user_prompt(candidate_words: list[str]) -> str:
    return USER_PROMPT_TEMPLATE.format(candidate_words=", ".join(candidate_words))


def call_llm(client: OpenAI, candidate_words: list[str]) -> dict:
    """Single API call returning the parsed JSON object."""
    completion = client.chat.completions.create(
        model=MODEL,
        messages=[
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_user_prompt(candidate_words)},
        ],
        temperature=0.8,
        response_format={"type": "json_object"},
    )
    content = completion.choices[0].message.content or ""
    return json.loads(content)


def validate(payload: dict, candidate_words: list[str]) -> tuple[bool, str]:
    """Light sanity check. Returns (ok, reason)."""
    required = {"title", "article", "options", "answers", "explanations"}
    if not required.issubset(payload):
        return False, f"missing keys: {required - set(payload)}"
    options = payload["options"]
    if not isinstance(options, dict) or len(options) != OPTIONS_PER_ARTICLE:
        return False, f"options must have {OPTIONS_PER_ARTICLE} entries, got {len(options) if isinstance(options, dict) else type(options).__name__}"
    expected_letters = [chr(ord("A") + i) for i in range(OPTIONS_PER_ARTICLE)]
    if sorted(options.keys()) != expected_letters:
        return False, f"option keys must be A-O, got {sorted(options.keys())}"
    # All option words must be drawn from the candidate pool (case-insensitive),
    # and must be distinct.
    candidates_lower = {w.lower() for w in candidate_words}
    option_words_lower = [w.lower() for w in options.values()]
    if len(set(option_words_lower)) != OPTIONS_PER_ARTICLE:
        dupes = sorted({w for w in option_words_lower if option_words_lower.count(w) > 1})
        return False, f"options contain duplicates: {dupes}"
    invented = sorted(set(option_words_lower) - candidates_lower)
    if invented:
        return False, f"options contain words outside the candidate pool: {invented}"

    answers = payload["answers"]
    if sorted(answers.keys()) != [str(i) for i in range(26, 36)]:
        return False, f"answers keys must be '26'..'35', got {sorted(answers.keys())}"
    answer_letters = [answers[str(i)] for i in range(26, 36)]
    if len(set(answer_letters)) != ANSWER_WORDS_PER_ARTICLE:
        dupes = [l for l in set(answer_letters) if answer_letters.count(l) > 1]
        return False, f"duplicate answer letters across blanks: {dupes}"
    if any(l not in expected_letters for l in answer_letters):
        return False, f"answer letter not in A-O: {answer_letters}"

    # All placeholders present.
    for n in range(26, 36):
        if f"[{n}]" not in payload["article"]:
            return False, f"article missing placeholder [{n}]"

    # The 5 letters NOT used in answers correspond to distractors; those words must not
    # appear in the article body (whole-word, case-insensitive).
    distractor_letters = set(expected_letters) - set(answer_letters)
    distractor_words = [options[l] for l in distractor_letters]
    article_lower = payload["article"].lower()
    for d in distractor_words:
        if re.search(rf"\b{re.escape(d.lower())}\b", article_lower):
            return False, f"distractor word leaked into article: {d!r}"

    # Explanations key set must match the 10 blanks.
    if sorted(payload["explanations"].keys()) != [str(i) for i in range(26, 36)]:
        return False, f"explanations keys must be '26'..'35', got {sorted(payload['explanations'].keys())}"
    return True, "ok"


def article_path(index: int) -> Path:
    return DATASET_DIR / f"article_{index:02d}.json"


def already_done(index: int) -> bool:
    p = article_path(index)
    if not p.exists():
        return False
    try:
        json.loads(p.read_text(encoding="utf-8"))
        return True
    except json.JSONDecodeError:
        return False


def main(argv: Iterable[str]) -> int:
    if API_KEY == "YOUR_API_KEY_HERE":
        print("ERROR: set LLM_API_KEY (and optionally LLM_BASE_URL / LLM_MODEL) before running.", file=sys.stderr)
        print("  export LLM_API_KEY=sk-...", file=sys.stderr)
        print("  export LLM_BASE_URL=https://api.openai.com/v1   # or your provider", file=sys.stderr)
        print("  export LLM_MODEL=gpt-4o-mini", file=sys.stderr)
        return 2

    DATASET_DIR.mkdir(parents=True, exist_ok=True)
    buckets = load_words()
    print(f"Vocabulary loaded: noun={len(buckets['noun'])}, verb={len(buckets['verb'])}, "
          f"adj={len(buckets['adj'])}, adv={len(buckets['adv'])}")

    client = OpenAI(api_key=API_KEY, base_url=BASE_URL)
    rng = random.Random()  # non-deterministic across runs; pass a seed here for reproducibility

    pbar = tqdm(range(1, TOTAL_ARTICLES + 1), desc="generating", unit="article")
    succeeded = skipped = failed = 0
    for i in pbar:
        if already_done(i):
            skipped += 1
            pbar.set_postfix(ok=succeeded, skip=skipped, fail=failed)
            continue

        last_exc: Exception | None = None
        for attempt in range(1, MAX_ATTEMPTS_PER_ARTICLE + 1):
            try:
                candidate_words = sample_candidate_words(buckets, rng)
                payload = call_llm(client, candidate_words)
                ok, reason = validate(payload, candidate_words)
                if not ok:
                    raise ValueError(f"validation failed: {reason}")
                payload["_meta"] = {
                    "index": i,
                    "candidate_words": candidate_words,
                    "model": MODEL,
                    "attempt": attempt,
                }
                article_path(i).write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                succeeded += 1
                last_exc = None
                break
            except Exception as exc:  # noqa: BLE001 — we want to decide retryability at runtime
                last_exc = exc
                retryable = is_retryable_error(exc)
                if attempt < MAX_ATTEMPTS_PER_ARTICLE and retryable:
                    delay = retry_delay_seconds(attempt)
                    print(
                        f"\n[article {i:02d}] attempt {attempt}/{MAX_ATTEMPTS_PER_ARTICLE} failed: {exc!r}; retrying in {delay:.1f}s",
                        file=sys.stderr,
                    )
                    time.sleep(delay)
                    continue
                break

        if last_exc is not None:
            failed += 1
            print(f"\n[article {i:02d}] FAILED: {last_exc!r}", file=sys.stderr)
        pbar.set_postfix(ok=succeeded, skip=skipped, fail=failed)

    print(f"\nDone. new={succeeded}, skipped={skipped}, failed={failed}")
    print(f"Files in dataset/: {len(list(DATASET_DIR.glob('article_*.json')))}/{TOTAL_ARTICLES}")
    if failed:
        print("Re-run the script to retry the failed indices (already-saved files are skipped).")
    return 0 if failed == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
