"""Instagram adapter: Instaloader, anonymous (NO login, no password, no cookies).

Needs the patched Instaloader pinned in requirements.txt (pull request #2807): the normal release can no longer
read posts when logged out. The patch makes Instaloader read each post's public web page instead.

To be gentle with Instagram (and avoid blocks) this adapter:
  * normal runs only read posts from the last few days (first scrape of an account reads more),
  * waits a few seconds between posts and between accounts,
  * stops the whole run as soon as Instagram says "too many requests", and keeps what it already got.
Later, if you ever want a logged-in account, this is the one file to change (see _get_loader)."""
import base64
import json
import os
import random
import time
from datetime import datetime, timedelta, timezone

from ..models import Post

MAX_CATCHUP_DAYS = 21     # after an outage, how far back the next run may go
WINDOW_DAYS = 3             # normal runs: only posts from the last N days (the 2 first posts of a profile may be pinned)
PINNED_SLOTS = 3            # Instagram allows up to 3 pinned posts, shown first whatever their date
POST_DELAY = (2.5, 5.0)     # seconds between two posts
ACCOUNT_DELAY = (6.0, 10.0) # seconds between two accounts
MAX_SKIPS = 3               # give up on an account after this many posts in a row that cannot be read

_loader = None
_session_note = None        # what happened with the optional logged-in session (shown in status.json, never the cookies themselves)
_blocked = None             # set to a message once Instagram refuses us: every later account fails fast
_hard_streak = 0            # accounts in a row whose profile page could not be opened
_last_account_at = None


def _use_session(L):
    """OPTIONAL logged-in session (never a password): IG_USERNAME + IG_SESSION_B64 (base64 of the browser's Instagram cookies as JSON,
    made on your PC by tools/make_session.py). If it is missing or rejected we carry on anonymously and say so in status.json."""
    global _session_note
    user, blob = (os.environ.get("IG_USERNAME") or "").strip(), (os.environ.get("IG_SESSION_B64") or "").strip()
    if not (user and blob):
        return
    try:
        cookies = json.loads(base64.b64decode(blob))
        L.load_session(user, cookies)
        who = L.test_login()
    except Exception as e:                          # bad secret, network problem ... (the message never contains the cookies)
        _session_note = f"logged-in session could not be used ({type(e).__name__}); reading anonymously"
        print("  [instagram] " + _session_note)
        return
    if who and who.lower() == user.lower():
        _session_note = f"logged in as {who} (saved session)"
    else:
        _session_note = "saved Instagram session is no longer valid (make a new one with tools/make_session.py); reading anonymously"
        L.context.username = None
        L.context._session.cookies.clear()          # do not send half-valid cookies
    print("  [instagram] " + _session_note)


def _get_loader():
    """One shared Instaloader: logged in when a saved session is provided (see _use_session), else anonymous."""
    global _loader
    if _loader is None:
        import instaloader
        _loader = instaloader.Instaloader(
            download_pictures=False, download_videos=False, download_video_thumbnails=False,
            download_geotags=False, download_comments=False, save_metadata=False, compress_json=False,
            quiet=True, max_connection_attempts=2, request_timeout=30)
        _use_session(_loader)
    return _loader


def _images(p):
    """URLs of the pictures of a post (every slide of a carousel; a video gives its cover picture)."""
    try:
        if p.typename == "GraphSidecar":
            return [n.display_url for n in p.get_sidecar_nodes()]
        return [p.url]
    except Exception:
        return []


def _is_rate_limit(exc):
    msg = str(exc).lower()
    return any(k in msg for k in ("429", "too many", "feedback_required", "please wait", "rate limit", "challenge"))


def fetch(account, limit, first=False):
    """Returns (info, posts). info["partial"] is True when the account could not be read completely."""
    global _blocked, _hard_streak, _last_account_at
    import instaloader
    from instaloader.exceptions import (AbortDownloadException, ConnectionException, InstaloaderException,
                                        LoginRequiredException, TooManyRequestsException)
    if os.environ.get("SKIP_INSTALOADER"):          # set on GitHub, where Instagram always shows its login wall
        raise RuntimeError("free Instaloader route switched off (SKIP_INSTALOADER)")
    if _blocked:
        raise RuntimeError(_blocked)
    if _last_account_at is not None:
        time.sleep(random.uniform(*ACCOUNT_DELAY))
    _last_account_at = time.time()

    L, handle = _get_loader(), account["handle"]
    try:
        profile = instaloader.Profile.from_username(L.context, handle)
        _hard_streak = 0
    except (LoginRequiredException, ConnectionException, TooManyRequestsException, AbortDownloadException) as e:
        _hard_streak += 1
        if _hard_streak >= 3 or isinstance(e, (TooManyRequestsException, AbortDownloadException)) or _is_rate_limit(e):
            _blocked = f"Instagram is refusing this connection ({type(e).__name__}); remaining accounts skipped, will retry next run"
        raise RuntimeError(f"{type(e).__name__}: {str(e)[:140]}") from e

    cutoff, days = None, WINDOW_DAYS
    if not first:
        since = account.get("since")            # when this account last finished a run without problems
        if since:                               # after an outage go back far enough to catch up (at most MAX_CATCHUP_DAYS)
            try:
                gap = (datetime.now(timezone.utc) - datetime.fromisoformat(since)).days + 2
                days = min(max(WINDOW_DAYS, gap), MAX_CATCHUP_DAYS)
            except ValueError:
                pass
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        limit = min(max(limit, 2 * days), 30)   # a longer window may hold more posts
    posts, seen, skipped, note = [], 0, 0, None
    try:
        for p in profile.get_posts():
            seen += 1
            if seen > limit:
                break
            try:
                taken = p.date_utc.replace(tzinfo=timezone.utc)
                if cutoff and taken < cutoff:
                    if seen > PINNED_SLOTS:
                        break                       # newest-first order: everything after this is older too
                    continue                        # an old pinned post at the top: skip it, keep looking
                posts.append(Post("instagram", handle, p.shortcode, f"https://www.instagram.com/p/{p.shortcode}/",
                                  p.caption or "", taken, _images(p),
                                  is_video=bool(p.is_video or getattr(p, "product_type", None) == "clips")))
                skipped = 0
            except (TooManyRequestsException, AbortDownloadException):
                raise
            except ConnectionException as e:
                if _is_rate_limit(e):
                    raise
                skipped += 1
                note = f"post skipped: {type(e).__name__}"
            except InstaloaderException as e:       # a single unreadable / gated post: skip it and carry on
                skipped += 1
                note = f"post skipped: {type(e).__name__}"
            if skipped >= MAX_SKIPS:
                note = f"stopped after {MAX_SKIPS} unreadable posts in a row ({note})"
                break
            time.sleep(random.uniform(*POST_DELAY))
    except (TooManyRequestsException, AbortDownloadException, ConnectionException) as e:
        _blocked = f"Instagram asked us to slow down ({type(e).__name__}); remaining accounts skipped, will retry next run"
        note = _blocked
    partial = bool(_blocked) or skipped >= MAX_SKIPS
    if _session_note and not note:
        note = _session_note
    return {"avatar_url": None, "partial": partial, "note": note}, posts
