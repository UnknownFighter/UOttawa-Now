"""Multi-provider free LLM classifier with caching and keyword/TF-IDF fallback."""
import hashlib
import json
import os
import urllib.error
import urllib.request
from pathlib import Path

from .categorize import CATEGORY_SPECS, classify_event

ALLOWED_IDS = [k for k in CATEGORY_SPECS if k != "other"] + ["other"]
DEFAULT_CACHE_PATH = Path(__file__).resolve().parent.parent / "data" / "llm_cache.json"


def _providers():
    providers = []
    groq_key = os.getenv("GROQ_API_KEY", "").strip()
    if groq_key:
        providers.append({
            "name": "groq",
            "base_url": os.getenv("GROQ_BASE_URL", "https://api.groq.com/openai/v1").rstrip("/"),
            "model": os.getenv("GROQ_MODEL", "openai/gpt-oss-20b").strip(),
            "api_key": groq_key,
        })

    or_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if or_key:
        providers.append({
            "name": "openrouter",
            "base_url": os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").rstrip("/"),
            "model": os.getenv("OPENROUTER_MODEL", "openrouter/free").strip(),
            "api_key": or_key,
        })

    # Optional single generic OpenAI-compatible provider if configured
    generic_key = os.getenv("LLM_API_KEY", "").strip()
    generic_url = os.getenv("LLM_BASE_URL", "").strip().rstrip("/")
    if generic_key and generic_url:
        providers.append({
            "name": "custom",
            "base_url": generic_url,
            "model": os.getenv("LLM_MODEL", "openai/gpt-oss-20b").strip(),
            "api_key": generic_key,
        })
    return providers


def _cache_key(title, body, valid_ids):
    payload = json.dumps({"t": title or "", "b": (body or "")[:1200], "ids": valid_ids}, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _load_cache(cache_path):
    try:
        if cache_path.exists():
            data = json.loads(cache_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
    except Exception:
        pass
    return {}


def _save_cache(cache_path, cache):
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        cache_path.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        pass


def _call_provider(prov, prompt, valid_ids):
    headers = {
        "Authorization": f"Bearer {prov['api_key']}",
        "Content-Type": "application/json",
    }
    if prov["name"] == "openrouter":
        headers["HTTP-Referer"] = "https://unknownfighter.github.io/UOttawa-Now/"
        headers["X-Title"] = "uOttawa Events"

    body = {
        "model": prov["model"],
        "temperature": 0.1,
        "messages": [
            {"role": "system", "content": "Return ONLY a valid JSON array of category IDs from the allowed list."},
            {"role": "user", "content": prompt},
        ],
    }
    req = urllib.request.Request(
        f"{prov['base_url']}/chat/completions",
        data=json.dumps(body).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = json.loads(resp.read().decode("utf-8"))

    content = (raw.get("choices", [{}])[0].get("message", {}).get("content") or "").strip()
    start, end = content.find("["), content.rfind("]") + 1
    if start == -1 or end <= start:
        return []
    parsed = json.loads(content[start:end])
    if not isinstance(parsed, list):
        return []
    return [c for c in dict.fromkeys(parsed) if isinstance(c, str) and c in valid_ids][:4]


def classify_with_llm(title, body, account_default="other", allowed_ids=None, cache_path=DEFAULT_CACHE_PATH):
    valid = [c for c in (allowed_ids or ALLOWED_IDS) if c in CATEGORY_SPECS] or ALLOWED_IDS
    key = _cache_key(title, body, valid)
    cache = _load_cache(cache_path)

    cached = cache.get(key)
    if isinstance(cached, list) and cached:
        filtered = [c for c in cached if c in valid][:4]
        if filtered:
            return filtered

    providers = _providers()
    if not providers:
        return classify_event(title, body, account_default=account_default, allowed_ids=valid)

    rules = (
        "Rules:\n"
        "- Use 'gaming' ONLY for video games, esports, LANs, or tabletop/board-game club play—do NOT use 'gaming' for sports matches or casual icebreaker/group games.\n"
        "- Use 'sports' for athletics, intramurals, soccer/basketball/hockey, and physical tournaments.\n"
        "- Use 'wellness' ONLY for mental health, mindfulness, stress relief, counseling, or health/wellbeing initiatives—not general socializing or unrelated events.\n"
        "- Only pick categories clearly supported by the event; prefer 1 to 3 tags."
    )
    prompt = (
        f"Pick 1 to 4 categories from [{', '.join(valid)}] that best fit this university club event. "
        "Order from most relevant to least relevant. Output ONLY a JSON array.\n"
        f"{rules}\n"
        f"Title: {title}\nText: {(body or '')[:1200]}"
    )

    for prov in providers:
        try:
            tags = _call_provider(prov, prompt, valid)
            if tags:
                cache[key] = tags
                _save_cache(cache_path, cache)
                return tags
        except urllib.error.HTTPError:
            continue
        except Exception:
            continue

    return classify_event(title, body, account_default=account_default, allowed_ids=valid)
