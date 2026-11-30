"""Measure how good the category labels are. Run from the project folder:

    python tools/eval_categories.py --keywords      keyword fallback only (free, instant)
    python tools/eval_categories.py --limit 12      only the first 12 examples (saves your free daily requests)
    python tools/eval_categories.py                 the LLM too, if GROQ_API_KEY / OPENROUTER_API_KEY is set
                                                    (about 9 seconds per example on Groq's free plan)

A result counts as GOOD when at least one acceptable category is present, and as WRONG when a forbidden one appears.
Edit tools/category_cases.py to add your own examples."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from category_cases import CASES                         # noqa: E402
from pipeline import llm_classify                         # noqa: E402
from pipeline.categorize import CATEGORY_SPECS, classify_event   # noqa: E402

use_llm = "--keywords" not in sys.argv and bool(llm_classify._providers())
if "--keywords" not in sys.argv and not use_llm:
    print("No API key found (GROQ_API_KEY / OPENROUTER_API_KEY): testing the keyword fallback only.\n")
cache = os.path.join(tempfile.mkdtemp(), "eval_cache.json")        # never touches data/llm_cache.json
valid = list(CATEGORY_SPECS)
limit = int(sys.argv[sys.argv.index("--limit") + 1]) if "--limit" in sys.argv else len(CASES)
CASES = CASES[:limit]            # --limit 12: free OpenRouter allows ~50 requests a day, do not spend them all here
good = wrong = total_tags = from_llm = 0
for text, ok, forbidden in CASES:
    title = text.split(".")[0][:90]
    if use_llm:
        tags, src = llm_classify.classify(title, text, "other", valid, club="", cache_path=cache)
    else:
        tags, src = classify_event(title, text, account_default="other", allowed_ids=valid), "keywords"
    from_llm += src == "llm"
    is_good, bad = bool(set(tags) & ok), sorted(set(tags) & forbidden)
    good += is_good
    wrong += bool(bad)
    total_tags += len(tags)
    if not is_good or bad:
        print(f"{'MISS ' if not is_good else 'WRONG'} {tags}  wanted one of {sorted(ok)}  unwanted {bad}\n      {text[:90]}")
n = len(CASES)
print(f"\n{good}/{n} with a good category | {wrong} with a wrong tag | {total_tags / n:.1f} tags per event | "
      f"{from_llm} answered by the LLM, {n - from_llm} by keywords")
print("LLM stats:", llm_classify.get_stats() if use_llm else "(not used)")
