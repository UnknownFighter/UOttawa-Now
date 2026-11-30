"""Event categorizer: a free LLM (Groq / OpenRouter / any OpenAI-compatible API) with a keyword fallback.

Why it is built this way
  * Free plans are small (Groq gpt-oss-20b: 30 requests/min, 1,000/day, only 8,000 tokens/min), so we
    pace our calls, retry politely when told to wait, and stop after LLM_MAX_CALLS calls per run.
  * Answers are cached in data/llm_cache.json, so an event is only ever classified once.
  * If the LLM is unavailable for any reason, the keyword classifier (categorize.py) answers instead, and the event
    is marked category_src="keywords" so a later run can try the LLM again.
  * Everything that happens is counted in STATS (shown in the Actions log and in site/data/status.json)."""
import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path

from .categorize import CATEGORY_SPECS, classify_event

PROMPT_VERSION = "v2"      # change when you edit the prompt or the hints below: old cached answers are then ignored
MAX_TAGS = 3
MAX_BODY_CHARS = 900       # the first lines of a caption say what the event is; more text just costs tokens
MAX_CACHE_ENTRIES = 3000
CALL_BUDGET = int(os.getenv("LLM_MAX_CALLS") or "45")        # LLM requests allowed per run
MIN_INTERVAL = {                                            # seconds between two calls to the same provider
    "groq": float(os.getenv("GROQ_MIN_INTERVAL", "9")),     # 8,000 tokens/min on the free plan, ~1,000 tokens per call
    "openrouter": float(os.getenv("OPENROUTER_MIN_INTERVAL", "4")),   # free models: 20 requests/min
    "custom": float(os.getenv("LLM_MIN_INTERVAL", "2")),
}
# OpenRouter's free models come and go. We try these in order and skip any that no longer exist; "openrouter/free" is the
# last resort (it can pick a very small model). Set OPENROUTER_MODEL (comma separated) to use your own list.
DEFAULT_OPENROUTER_MODELS = ["nvidia/nemotron-3-super-120b-a12b:free", "google/gemma-4-31b-it:free",
                             "nvidia/nemotron-3.5-lightning:free", "openrouter/free"]
MAX_MODELS_PER_QUESTION = 2    # if the first model gives no usable answer, one more model is tried (each try uses a free request)
DEFAULT_CACHE_PATH = Path(__file__).resolve().parent.parent / "data" / "llm_cache.json"

# One line per category: what it MEANS, so the model does not guess from the id alone.
CATEGORY_HINTS = {
    "study": "study groups, exam prep, midterm/final review, tutoring",
    "academic": "lectures, panels, guest speakers, seminars, debates, research talks",
    "workshops": "hands-on skill-building sessions (coding, design, first aid, resume writing...)",
    "career": "jobs, internships, co-op, CV/resume help, interviews, employer info sessions",
    "networking": "meeting professionals or alumni, industry nights, mixers",
    "social": "parties, hangouts, galas, pub nights, icebreakers, just having fun together",
    "cultural": "cultural or heritage celebrations, diaspora communities, language exchange, cultural shows",
    "arts": "art, music, film, open mic, theatre, poetry, crafts, photography",
    "sports": "physical activity and athletic events (intramurals, basketball, running, yoga); NOT board or video games",
    "gaming": "video games, esports, board/card/tabletop games, game nights, chess",
    "outdoors": "hikes, camping, skiing, trips in nature",
    "wellness": "mental health, mindfulness, self-care, therapy dogs, stress relief",
    "sustainability": "environment, climate, recycling, thrift or clothing swaps, repair",
    "volunteering": "giving time to help others (food drives, clean-ups, community service)",
    "fundraising": "raising money for a cause (bake sale, charity, donation drive)",
    "activism": "protests, rallies, advocacy, awareness campaigns, petitions",
    "competitions": "contests with winners (hackathons, case competitions, tournaments with prizes)",
    "food": "events where food is a main attraction (meals, cooking, bake sale, potluck); NOT just 'snacks provided'",
    "freebies": "giveaways or free stuff to take (free store, swag, merch); NOT just 'free admission' or 'free event'",
    "spiritual": "religious or spiritual gatherings (prayer, Bible study, Jumu'ah, interfaith)",
    "campus": "student-union and club business: general assemblies, elections, club fairs, orientation, open houses",
    "other": "only if nothing else fits (never combined with another category)",
}

EXAMPLES = [
    ("Resume Workshop. Learn how to write a CV that stands out. March 3, 6-8 PM. Free!", ["career", "workshops"]),
    ("ONE LAST GAME NIGHT before exams! Board games, card games and UNO. Snacks provided. Free event.", ["gaming", "social"]),
    ("Study session tonight 7pm. Free pizza! Come study for the midterms with us.", ["study"]),
    ("Free Store open this week! Grab free clothes, books and household items.", ["freebies", "sustainability"]),
]

_last_call = {}            # provider name -> time of the last request
_disabled = {}             # provider name -> why it is switched off for the rest of the run
_bad_models = set()        # models that no longer exist (404), skipped for the rest of the run
STATS = {"llm_calls": 0, "cache_hits": 0, "keyword_fallbacks": 0, "rate_limited": 0, "errors": 0,
         "budget_skipped": 0, "last_error": None, "by_model": {}}


def reset_stats():
    for k in STATS:
        STATS[k] = None if k == "last_error" else ({} if k == "by_model" else 0)
    _disabled.clear()
    _bad_models.clear()
    _last_call.clear()


def get_stats():
    return dict(STATS, disabled=dict(_disabled))


def _err(msg):
    STATS["errors"] += 1
    STATS["last_error"] = msg[:160]
    print("  LLM:", msg[:160])


# ------------------------------------------------------------------ providers (OpenAI-compatible)
def _providers():
    out = []
    if os.getenv("GROQ_API_KEY", "").strip():
        out.append({"name": "groq", "api_key": os.environ["GROQ_API_KEY"].strip(),
                    "base_url": os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/"),
                    "models": [os.getenv("GROQ_MODEL", "").strip() or "openai/gpt-oss-20b"]})
    if os.getenv("OPENROUTER_API_KEY", "").strip():
        out.append({"name": "openrouter", "api_key": os.environ["OPENROUTER_API_KEY"].strip(),
                    "base_url": os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/"),
                    "models": [m.strip() for m in os.getenv("OPENROUTER_MODEL", "").split(",") if m.strip()]
                              or list(DEFAULT_OPENROUTER_MODELS)})
    if os.getenv("LLM_API_KEY", "").strip() and os.getenv("LLM_BASE_URL", "").strip():
        out.append({"name": "custom", "api_key": os.environ["LLM_API_KEY"].strip(),
                    "base_url": os.environ["LLM_BASE_URL"].strip().rstrip("/"),
                    "models": [os.getenv("LLM_MODEL", "").strip() or "openai/gpt-oss-20b"]})
    return [p for p in out if p["name"] not in _disabled]


def _system_prompt(valid):
    cats = "\n".join(f"- {c}: {CATEGORY_HINTS.get(c, CATEGORY_SPECS.get(c, {}).get('en', c))}" for c in valid)
    shots = "\n".join(f'Event: {t}\nAnswer: {json.dumps({"categories": a})}' for t, a in EXAMPLES if all(x in valid for x in a))
    return (
        "You label events of University of Ottawa student clubs (English or French) with categories.\n"
        "Categories:\n" + cats + "\n\n"
        "Rules:\n"
        f"1. Choose 1 to {MAX_TAGS} categories, most relevant first. Prefer 1 or 2; add more only if clearly a main theme.\n"
        "2. Judge what the event IS, not isolated words. A month name (March, May) is just a date. 'Free event' or 'free entry' "
        "does not make it 'freebies'. 'Snacks provided' does not make it 'food'. A board-game night is 'gaming', not 'sports'.\n"
        "3. The club's usual category is a hint only; keep it when it fits the event.\n"
        "4. Use 'other' only alone.\n"
        'Answer with ONLY a JSON object: {"categories": ["id", ...]} using the ids above.\n\n' + shots)


def _user_prompt(title, body, club, usual):
    return (f"Club: {club or 'unknown'} (usual category: {usual})\n"
            f"Title: {title}\nText: {(body or '')[:MAX_BODY_CHARS]}")


def _parse_tags(content, valid):
    """Accepts {"categories": [...]}, a bare [...] list, code fences, or text around the JSON."""
    content = re.sub(r"```(?:json)?", "", content or "").strip()
    data = None
    for opener, closer in (("{", "}"), ("[", "]")):
        a, b = content.find(opener), content.rfind(closer) + 1
        if a != -1 and b > a:
            try:
                data = json.loads(content[a:b])
                break
            except ValueError:
                continue
    if isinstance(data, dict):
        data = data.get("categories") or data.get("tags") or data.get("category") or []
    if isinstance(data, str):
        data = [data]
    if not isinstance(data, list):
        return []
    tags = [c.strip().lower() for c in data if isinstance(c, str)]
    tags = [c for c in dict.fromkeys(tags) if c in valid]
    if "other" in tags and len(tags) > 1:
        tags.remove("other")
    return tags[:MAX_TAGS]


class _Wait(Exception):
    def __init__(self, seconds):
        self.seconds = seconds


def _post(prov, system, user, json_mode):
    body = {"model": prov["model"], "temperature": 0.1,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
    if prov["name"] == "groq" and "gpt-oss" in prov["model"]:
        body["reasoning_effort"] = "low"                       # these models always think; keep it short (fewer tokens)
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    headers = {"Authorization": f"Bearer {prov['api_key']}", "Content-Type": "application/json"}
    if prov["name"] == "openrouter":
        headers["HTTP-Referer"] = "https://unknownfighter.github.io/UOttawa-Now/"
        headers["X-Title"] = "uOttawa Events"
    req = urllib.request.Request(f"{prov['base_url']}/chat/completions", data=json.dumps(body).encode("utf-8"),
                                 headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = json.loads(resp.read().decode("utf-8"))
    return (raw.get("choices") or [{}])[0].get("message", {}).get("content") or ""


def _ask(prov, system, user, valid):
    """One question to one provider: tries its models in order (at most MAX_MODELS_PER_QUESTION). Returns tags or None."""
    tried = 0
    for model in prov["models"]:
        if model in _bad_models or prov["name"] in _disabled:
            continue
        if tried >= MAX_MODELS_PER_QUESTION:
            break
        tried += 1
        tags = _ask_model(dict(prov, model=model), system, user, valid)
        if tags:
            STATS["by_model"][model] = STATS["by_model"].get(model, 0) + 1
            return tags, model
    return None


def _ask_model(prov, system, user, valid):
    """One question to one model, with pacing and polite retries. Returns tags or None."""
    json_mode = prov["name"] == "groq" or prov.get("json_mode", False)
    for attempt in range(3):
        gap = MIN_INTERVAL.get(prov["name"], 2.0) - (time.monotonic() - _last_call.get(prov["name"], -1e9))
        if gap > 0:
            time.sleep(gap)
        _last_call[prov["name"]] = time.monotonic()
        STATS["llm_calls"] += 1
        try:
            return _parse_tags(_post(prov, system, user, json_mode), valid) or None
        except urllib.error.HTTPError as e:
            detail = ""
            try:
                detail = e.read().decode("utf-8", "replace")[:120]
            except Exception:
                pass
            if e.code in (429, 413):                           # too many requests / too many tokens this minute
                STATS["rate_limited"] += 1
                try:
                    wait = float(e.headers.get("Retry-After", "") or 0)
                except ValueError:
                    wait = 0
                wait = wait or 10 * (attempt + 1)
                if wait > 45:                                  # daily limit reached: stop using this provider today
                    _disabled[prov["name"]] = f"limit reached (retry in {int(wait)}s)"
                    _err(f"{prov['name']}: rate limit, switched off for this run")
                    return None
                _err(f"{prov['name']}: HTTP {e.code}, waiting {int(wait)}s")
                time.sleep(wait)
                continue
            if e.code == 404 or (e.code == 400 and ("model" in detail.lower() or "endpoint" in detail.lower())):
                _bad_models.add(prov["model"])                 # the model was removed from the free list
                _err(f"{prov['name']}: model {prov['model']} not available (HTTP {e.code}), trying the next one")
                return None
            if e.code in (401, 403):
                _disabled[prov["name"]] = f"HTTP {e.code}: check the API key"
                _err(f"{prov['name']}: HTTP {e.code} - check the API key secret")
                return None
            if e.code == 400 and json_mode and attempt == 0:   # model without JSON mode: ask again without it
                prov["json_mode"], json_mode = False, False
                continue
            _err(f"{prov['name']}: HTTP {e.code} {detail}")
            return None
        except Exception as e:                                 # timeouts, network, bad JSON from the server
            _err(f"{prov['name']}: {type(e).__name__}")
            time.sleep(2)
    return None


# ------------------------------------------------------------------ cache
def _key(title, body, club, valid):
    payload = json.dumps({"v": PROMPT_VERSION, "t": title or "", "b": (body or "")[:MAX_BODY_CHARS], "c": club or "", "ids": valid},
                         ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _load_cache(path):
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        # entries written by the first version were bare lists: drop them (they came from the old prompt)
        return {k: v for k, v in data.items() if isinstance(v, dict) and v.get("v") == PROMPT_VERSION} if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_cache(path, cache):
    try:
        if len(cache) > MAX_CACHE_ENTRIES:
            for k, _ in sorted(cache.items(), key=lambda kv: kv[1].get("t", 0))[:len(cache) - MAX_CACHE_ENTRIES]:
                del cache[k]
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(json.dumps(cache, ensure_ascii=False, indent=1), encoding="utf-8")
    except Exception:
        pass


# ------------------------------------------------------------------ public API
def classify(title, body, account_default="other", allowed_ids=None, club="", cache_path=DEFAULT_CACHE_PATH):
    """Returns (tags, source) with source "llm" (fresh or cached answer) or "keywords" (fallback)."""
    valid = [c for c in (allowed_ids or list(CATEGORY_SPECS)) if c in CATEGORY_SPECS] or list(CATEGORY_SPECS)
    key = _key(title, body, club, valid)
    cache = _load_cache(cache_path)
    hit = cache.get(key)
    if hit:
        tags = [c for c in hit.get("tags", []) if c in valid][:MAX_TAGS]
        if tags:
            STATS["cache_hits"] += 1
            return tags, "llm"

    def fallback():
        STATS["keyword_fallbacks"] += 1
        return classify_event(title, body, account_default=account_default, allowed_ids=valid, max_tags=MAX_TAGS), "keywords"

    providers = _providers()
    if not providers:
        return fallback()
    if STATS["llm_calls"] >= CALL_BUDGET:
        STATS["budget_skipped"] += 1
        return fallback()

    system, user = _system_prompt(valid), _user_prompt(title, body, club, account_default)
    for prov in providers:
        answer = _ask(prov, system, user, valid)
        if answer:
            tags, model = answer
            cache[key] = {"tags": tags, "model": model, "v": PROMPT_VERSION, "t": int(time.time())}
            _save_cache(cache_path, cache)
            return tags, "llm"
    return fallback()


def classify_with_llm(title, body, account_default="other", allowed_ids=None, cache_path=DEFAULT_CACHE_PATH, club=""):
    """Old name, kept so nothing else breaks. Returns the tags only."""
    return classify(title, body, account_default, allowed_ids, club, cache_path)[0]
