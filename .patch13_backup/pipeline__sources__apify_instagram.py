"""PAID BACKUP for Instagram (Apify). It is used ONLY for accounts that the free Instaloader route could not read
(on GitHub's servers Instagram shows a login wall, so that is normally ALL accounts there; on your own PC it is none).

Why it is cheap and safe:
  * ONE batched Apify run for all failed accounts (normal accounts + first-time accounts = at most 2 runs).
  * Normal runs ask only for posts since the account's last good run (at most APIFY_MAX_DAYS = 7 days back).
  * Every run is capped with Apify's own spending limit (APIFY_MAX_USD, default 1.00 US$ per run).
  * Nothing happens unless the secret APIFY_TOKEN exists. No token = no backup = no cost.
Settings (all optional, GitHub: Settings > Secrets and variables > Actions > Variables):
  APIFY_TOKEN (secret) | APIFY_MAX_USD (default 1.0) | APIFY_MAX_DAYS (default 7) | APIFY_ACTOR (default apify~instagram-scraper)"""
import os
import time
from datetime import datetime, timedelta, timezone

import requests

from ..models import Post

API = (os.environ.get("APIFY_API_BASE") or "https://api.apify.com").rstrip("/")   # APIFY_API_BASE only exists for tests
PRICE_PER_RESULT = 0.0023            # US$ for the official actor (2.30 per 1,000 results) - only used to print an estimate
DONE = ("SUCCEEDED", "FAILED", "ABORTED", "TIMED-OUT")


def _num(name, default):
    try:
        return float(os.environ.get(name) or default)
    except ValueError:
        return float(default)


def _failed(res):
    return res is None or isinstance(res, Exception)


def _days_back(account, now):
    """How many days back this account must be read (since its last good run, at most APIFY_MAX_DAYS)."""
    top = int(_num("APIFY_MAX_DAYS", 7))
    since = account.get("since")
    if not since:
        return 2
    try:
        gap = (now - datetime.fromisoformat(since)).days + 1
    except ValueError:
        return 2
    return max(1, min(gap, top))


def _when(value):
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=timezone.utc)
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _post_from_item(it, handle):
    code = it.get("shortCode")
    if not code or it.get("error"):
        return None
    images = [c.get("displayUrl") for c in (it.get("childPosts") or []) if c.get("displayUrl")]
    if not images:
        images = [u for u in (it.get("images") or []) if u] or ([it["displayUrl"]] if it.get("displayUrl") else [])
    is_video = it.get("type") == "Video" or it.get("productType") == "clips"
    return Post("instagram", handle, code, f"https://www.instagram.com/p/{code}/", it.get("caption") or "",
                _when(it.get("timestamp")), images, is_video=bool(is_video))


def _run(session, token, run_input, max_usd):
    """Start one Apify run, wait for it, return (items, finished_ok)."""
    head = {"Authorization": f"Bearer {token}"}
    r = session.post(f"{API}/v2/acts/{os.environ.get('APIFY_ACTOR') or 'apify~instagram-scraper'}/runs", headers=head,
                     params={"maxTotalChargeUsd": max_usd}, json=run_input, timeout=60)
    if r.status_code >= 400:
        raise RuntimeError(f"Apify refused the run: HTTP {r.status_code} {r.text[:160]}")
    run = r.json()["data"]
    deadline = time.time() + 60 * _num("APIFY_TIMEOUT_MIN", 25)
    while run.get("status") not in DONE:
        if time.time() > deadline:
            session.post(f"{API}/v2/actor-runs/{run['id']}/abort", headers=head, timeout=30)
            raise RuntimeError("Apify run took too long and was stopped")
        g = session.get(f"{API}/v2/actor-runs/{run['id']}", headers=head, params={"waitForFinish": 30}, timeout=60)
        g.raise_for_status()
        run = g.json()["data"]
    items, offset = [], 0
    while True:
        d = session.get(f"{API}/v2/datasets/{run['defaultDatasetId']}/items", headers=head,
                        params={"format": "json", "clean": "true", "offset": offset, "limit": 1000}, timeout=120)
        d.raise_for_status()
        page = d.json()
        items += page
        if len(page) < 1000:
            break
        offset += 1000
    return items, run.get("status") == "SUCCEEDED"


def _batch(group, first, token):
    """group = [(account, limit)]. Returns {handle: (info, posts)}."""
    now = datetime.now(timezone.utc)
    handles = {a["handle"].lower(): a for a, _ in group}
    run_input = {"directUrls": [f"https://www.instagram.com/{a['handle']}/" for a, _ in group],
                 "resultsType": "posts", "skipPinnedPosts": True}
    days = {}
    if first:
        run_input["resultsLimit"] = max(lim for _, lim in group)
    else:
        days = {a["handle"].lower(): _days_back(a, now) for a, _ in group}
        run_input["onlyPostsNewerThan"] = f"{max(days.values())} days"
        run_input["resultsLimit"] = min(max(max(lim for _, lim in group), 2 * max(days.values())), 30)
    print(f"  [apify] one run for {len(group)} accounts ({'first scrape' if first else 'since ' + run_input['onlyPostsNewerThan']})")
    with requests.Session() as s:
        items, ok = _run(s, token, run_input, _num("APIFY_MAX_USD", 1.0))
    print(f"  [apify] {len(items)} results (about ${len(items) * PRICE_PER_RESULT:.2f}); run finished normally: {ok}")
    posts = {h: [] for h in handles}
    for it in items:
        owner = (it.get("ownerUsername") or "").lower()
        if owner not in handles:                                   # fall back to the page we asked for
            owner = next((h for h in handles if f"/{h}/" in (it.get("inputUrl") or "").lower() + "/"), "")
        if owner not in handles:
            continue
        try:
            p = _post_from_item(it, handles[owner]["handle"])
        except (ValueError, TypeError, KeyError):
            p = None
        if p is None:
            continue
        if not first and p.taken_at < now - timedelta(days=days[owner]):
            continue                                              # the actor's own date filter is not always exact
        posts[owner].append(p)
    out = {}
    for h, a in handles.items():
        out[a["handle"]] = ({"avatar_url": None, "partial": not ok, "note": "read through the Apify backup"
                             + ("" if ok else " (run did not finish: will repeat next time)")}, posts[h])
    return out


def rescue(jobs, results):
    """jobs = [(account, state_key, first, limit)], results = {handle: (info, posts) | Exception | None}.
    Replaces the failed entries by Apify's answer (when APIFY_TOKEN is set). Never raises."""
    failed = [(a, first, lim) for a, _k, first, lim in jobs if _failed(results.get(a["handle"]))]
    if not failed:
        return results
    token = (os.environ.get("APIFY_TOKEN") or "").strip()
    if not token:
        print(f"  [apify] {len(failed)} accounts failed on the free route; no APIFY_TOKEN, so no paid backup")
        return results
    print(f"  [apify] {len(failed)} accounts could not be read for free; using the paid backup")
    for first in (True, False):
        group = [(a, lim) for a, f, lim in failed if f == first]
        if not group:
            continue
        try:
            results.update(_batch(group, first, token))
        except Exception as e:                                     # leave those accounts failed; the next run retries
            print(f"  [apify] FAILED: {type(e).__name__}: {str(e)[:200]}")
            for a, _ in group:
                results[a["handle"]] = RuntimeError(f"Apify backup failed: {str(e)[:120]}")
    return results
