"""SECOND FREE TRY for Instagram: the instagrapi library (Instagram's mobile API), used only for accounts that Instaloader could not read.

It needs NO new secret and NO password: it reuses the sessionid inside the same IG_SESSION_B64 secret as Instaloader (see tools/make_session.py).
Without that secret this file does nothing. It is gentle on purpose: a pause between accounts, and the whole step stops at the first sign that
Instagram wants a login check, a challenge or a pause (the remaining accounts then stay 'failed' and are retried next run).
Honest warning: instagrapi's own documentation says Instagram flags datacenter IPs (GitHub's servers are datacenter IPs), so this may fail on GitHub
exactly like Instaloader does. It costs nothing to try."""
import base64
import json
import os
import random
import time
from datetime import datetime, timedelta, timezone
from urllib.parse import unquote

from ..models import Post

WINDOW_DAYS = 3
MAX_CATCHUP_DAYS = 21
PINNED_SLOTS = 3
ACCOUNT_DELAY = (5.0, 9.0)
# error classes (by name) that mean "Instagram is asking for more than we can give": stop the whole step
STOP_ERRORS = {"LoginRequired", "ClientLoginRequired", "ChallengeRequired", "ChallengeError", "CaptchaChallengeRequired",
               "ChallengeRedirection", "ChallengeSelfieCaptcha", "ChallengeUnknownStep", "RecaptchaChallengeForm",
               "PleaseWaitFewMinutes", "RateLimitError", "ClientThrottledError", "ClientForbiddenError"}


def _failed(res):
    return res is None or isinstance(res, Exception)


def session_id():
    """The sessionid cookie from the IG_SESSION_B64 secret (or None)."""
    blob = (os.environ.get("IG_SESSION_B64") or "").strip()
    if not blob:
        return None
    try:
        sid = json.loads(base64.b64decode(blob)).get("sessionid")
    except Exception:
        return None
    return unquote(sid) if sid else None            # browsers store it percent-encoded (123%3Aabc...), the app uses 123:abc...


def make_client(sid):
    from instagrapi import Client
    cl = Client()
    cl.delay_range = [2, 5]                         # instagrapi's own random pause between requests
    cl.request_timeout = 30
    cl.login_by_sessionid(sid)
    return cl


def _post(m, handle):
    taken = m.taken_at if m.taken_at.tzinfo else m.taken_at.replace(tzinfo=timezone.utc)
    if m.media_type == 8 and m.resources:                          # album / carousel: every slide
        images = [str(r.thumbnail_url) for r in m.resources if r.thumbnail_url]
    else:
        images = [str(m.thumbnail_url)] if m.thumbnail_url else []
    return Post("instagram", handle, m.code, f"https://www.instagram.com/p/{m.code}/", m.caption_text or "", taken.astimezone(timezone.utc),
                images, is_video=(m.media_type == 2 or m.product_type == "clips"))


def fetch_account(cl, account, limit, first):
    """Returns (info, posts) like the other adapters."""
    handle = account["handle"]
    days = WINDOW_DAYS
    cutoff = None
    if not first:
        since = account.get("since")
        if since:
            try:
                days = min(max(WINDOW_DAYS, (datetime.now(timezone.utc) - datetime.fromisoformat(since)).days + 2), MAX_CATCHUP_DAYS)
            except ValueError:
                pass
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        limit = min(max(limit, 2 * days), 30)
    uid = cl.user_id_from_username(handle)
    posts = []
    for i, m in enumerate(cl.user_medias_v1(uid, limit), start=1):
        p = _post(m, handle)
        if cutoff and p.taken_at < cutoff:
            if i > PINNED_SLOTS:
                break                                              # newest first: everything after is older too
            continue
        posts.append(p)
    return {"avatar_url": None, "partial": False, "note": "read with instagrapi (second free route)"}, posts


def rescue(jobs, results):
    """jobs = [(account, state_key, first, limit)]. Replaces failed entries by instagrapi's answer when possible. Never raises."""
    failed = [(a, first, lim) for a, _k, first, lim in jobs if _failed(results.get(a["handle"]))]
    sid = session_id()
    if not failed or not sid or os.environ.get("SKIP_INSTAGRAPI"):
        return results
    print(f"  [instagrapi] {len(failed)} accounts could not be read by Instaloader; trying instagrapi (same saved session)")
    try:
        cl = make_client(sid)
    except Exception as e:
        print(f"  [instagrapi] could not log in with the saved session ({type(e).__name__}: {str(e)[:100]}); skipping")
        return results
    ok = 0
    for n, (acct, first, lim) in enumerate(failed):
        if n:
            time.sleep(random.uniform(*ACCOUNT_DELAY))
        try:
            results[acct["handle"]] = fetch_account(cl, acct, lim, first)
            ok += 1
        except Exception as e:
            name = type(e).__name__
            print(f"  [instagrapi] {acct['handle']}: {name}: {str(e)[:100]}")
            results[acct["handle"]] = RuntimeError(f"instagrapi {name}")
            if name in STOP_ERRORS:
                print("  [instagrapi] Instagram asked for a check or a pause: stopping this step (retry next run)")
                break
    print(f"  [instagrapi] {ok} of {len(failed)} accounts read")
    return results
