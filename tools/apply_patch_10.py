"""Patch 10 - run from the PROJECT FOLDER:   python tools/apply_patch_10.py
  --keep-github-schedule   leave the daily GitHub scrape switched on (default: it is switched off, see tools/LOCAL_RUNNER.md)

What it changes (each edit is an exact-text replacement in YOUR files; copies of the originals go to .patch10_backup/):
  * extract.py  : video-series / episode / newsletter / podcast posts are not events (unless they show real event cues);
                  every skipped post now records WHY.
  * run.py      : writes data/skipped_posts.json (why posts were not turned into events) and "skipped" counts in status.json;
                  an account that failed for days catches up on the posts it missed (up to 21 days back).
  * sources/instagram.py : the catch-up window itself.
  * ocr.py      : finds Tesseract in its default Windows folder (or TESSERACT_CMD) so OCR works when run on this PC.
  * update.yml  : switches the GitHub schedule off (scraping now runs on this PC).   * .gitignore : ignores local_run.log
If a block is not found (because you changed that code) the script says so and skips ONLY that edit."""
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKUP = ROOT / ".patch10_backup"
KEEP_SCHEDULE = "--keep-github-schedule" in sys.argv

EXTRACT_NEW = r'''LAST_SKIP = None      # why the last post did not become an event (run.py writes it to data/skipped_posts.json)


def _skip(reason):
    global LAST_SKIP
    LAST_SKIP = reason


# "Informational" posts that are never events: video series, episodes, a new video / podcast / newsletter / infographic ...
# They are dropped even when they contain a date, unless the post ALSO shows real event cues (screening, RSVP, in person ...).
STRONG_NON_EVENT_RE = re.compile(r"\b(?:" + "|".join([
    r"(?:informational|information|informative|educational|awareness|explainer|video|youtube) (?:video )?series",
    r"serie (?:de )?videos?", r"serie (?:d')?(?:information|informative|educative)",
    r"episode\s*#?\d+", r"(?:new|latest|next|nouvel|nouvelle) (?:episode|video|vlog|podcast|reel|article|blog ?post|newsletter|infographic|issue|numero)",
    r"nouvel episode", r"nouvelle video", r"podcast", r"infographic\w*", r"newsletter", r"infolettre", r"blog ?post",
    r"now (?:live|available|streaming)", r"watch (?:it |now |here )?on (?:youtube|our)", r"link in (?:our )?bio to (?:watch|read|listen)",
]) + r")\b")
EVENT_CUE_RE = re.compile(r"\b(?:screening|projection|viewing party|watch party|join us (?:in person|at)|in[- ]person|rsvp|register|registration|"
                          r"inscri\w+|doors|tickets?|billets?|recording|enregistrement|panel|workshop|atelier|salle|room \w*\d|local \w*\d)\b")


def _non_event_match(text, has_time, has_location):
    """Returns the reason (a short text) if the post is an announcement, else None."""
    n = dates.norm(text or "")
    m = STRONG_NON_EVENT_RE.search(n)
    if m and not EVENT_CUE_RE.search(n):
        return f"announcement: '{m.group(0)}' (video series / informational post)"
    m = NON_EVENT_RE.search(n)
    if m and not (has_time and has_location):
        return f"announcement: '{m.group(0)}' without a specific time and place"
    return None


def _is_non_event(text, has_time, has_location):
    """True for announcements. (A real event stays when it shows event cues, or a specific time AND a place.)"""
    return _non_event_match(text, has_time, has_location) is not None
'''

OLD_IS_NON_EVENT = '''def _is_non_event(text, has_time, has_location):
    """True for announcements. A real event stays only when the post gives BOTH a specific time and a place."""
    if not NON_EVENT_RE.search(dates.norm(text or "")):
        return False
    return not (has_time and has_location)
'''

CUTOFF_NEW = '''    cutoff, days = None, WINDOW_DAYS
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
'''

SKIPPED_LOG_NEW = '''    old_skips = storage.read_json(ROOT / "data" / "skipped_posts.json", {})      # why posts did NOT become events
    old_skips.update(ctx.get("skipped", {}))
    storage.write_json(ROOT / "data" / "skipped_posts.json",
                       dict(sorted(old_skips.items(), key=lambda kv: kv[1].get("posted_at", ""), reverse=True)[:200]))
    storage.write_json(ROOT / "data" / "state.json", state)
    keep_after ='''

# (file, what, already-applied marker, old text, new text)
EDITS = [
 ("pipeline/extract.py", "announcement patterns + skip reasons", "STRONG_NON_EVENT_RE", OLD_IS_NON_EVENT, EXTRACT_NEW),
 ("pipeline/extract.py", "record 'no date' skips", '_skip("no date found',
  '    if main is None:\n        return None                                  # no clear date anywhere -> skip the post\n',
  '    if main is None:\n        _skip("no date found in the caption or the poster text")\n        return None\n'),
 ("pipeline/extract.py", "record announcement skips", "why = _non_event_match(",
  '    if _is_non_event(raw, start_t is not None, bool(location)):\n        return None\n',
  '    why = _non_event_match(raw, start_t is not None, bool(location))\n    if why:\n        _skip(why)\n        return None\n'),
 ("pipeline/extract.py", "reset the skip reason per post", '_skip("hidden by an override',
  'def build_event(post, ocr_text, account, terms, cfg):\n    tz = ZoneInfo(cfg["timezone"])\n',
  'def build_event(post, ocr_text, account, terms, cfg):\n    _skip("hidden by an override in config.yaml, or not an event")\n    tz = ZoneInfo(cfg["timezone"])\n'),
 ("pipeline/run.py", "record why a post was skipped", 'entry["skip"] = reason',
  '    if ev is None:\n        return None                                   # no date -> not an event\n',
  '    if ev is None:\n        reason = extract.LAST_SKIP or "not an event"\n        entry["skip"] = reason\n'
  '        ctx.setdefault("skipped", {})[key] = {"handle": post.handle, "url": post.url, "reason": reason,\n'
  '                                              "text": (post.caption or "").replace("\\n", " ")[:110],\n'
  '                                              "posted_at": post.taken_at.isoformat()}\n        return "skipped"\n'),
 ("pipeline/run.py", "catch-up after an outage", 'dict(acct, since=',
  '            limit = cfg["posts_first_run"] if first else cfg["posts_per_run"]\n            by_platform.setdefault(plat, []).append((acct, skey, first, limit))\n',
  '            limit = cfg["posts_first_run"] if first else cfg["posts_per_run"]\n'
  '            if not first and state["accounts"][skey].get("last_ok"):      # lets the adapter catch up after a failed period\n'
  '                acct = dict(acct, since=state["accounts"][skey]["last_ok"])\n'
  '            by_platform.setdefault(plat, []).append((acct, skey, first, limit))\n'),
 ("pipeline/run.py", "skipped counts in status.json", '"skipped": outcome.count("skipped")',
  '"updates": outcome.count("updated")}', '"updates": outcome.count("updated"),\n                                "skipped": outcome.count("skipped")}'),
 ("pipeline/run.py", "write data/skipped_posts.json", 'skipped_posts.json',
  '    storage.write_json(ROOT / "data" / "state.json", state)\n    keep_after =', SKIPPED_LOG_NEW),
 ("pipeline/sources/instagram.py", "catch-up limit constant", "MAX_CATCHUP_DAYS = ",
  "\nWINDOW_DAYS = 3", "\nMAX_CATCHUP_DAYS = 21     # after an outage, how far back the next run may go\nWINDOW_DAYS = 3"),
 ("pipeline/sources/instagram.py", "catch-up window", "MAX_CATCHUP_DAYS)",
  "    cutoff = None if first else datetime.now(timezone.utc) - timedelta(days=WINDOW_DAYS)\n", CUTOFF_NEW),
 ("pipeline/ocr.py", "import os", "import os\n", "from io import BytesIO", "import os\nfrom io import BytesIO"),
 ("pipeline/ocr.py", "find Tesseract on Windows", "TESSERACT_CMD",
  "        import pytesseract\n        import requests\n",
  "        import pytesseract\n        import requests\n"
  "        cmd = os.getenv(\"TESSERACT_CMD\") or next((p for p in (r\"C:\\Program Files\\Tesseract-OCR\\tesseract.exe\",\n"
  "                                                           r\"C:\\Program Files (x86)\\Tesseract-OCR\\tesseract.exe\") if os.path.exists(p)), None)\n"
  "        if cmd:\n            pytesseract.pytesseract.tesseract_cmd = cmd\n"),
 (".gitignore", "ignore local_run.log", "local_run.log", None, "local_run.log\n"),
]


def read(path):
    raw = path.read_bytes().decode("utf-8")
    return raw.replace("\r\n", "\n"), "\r\n" in raw


def write(path, text, crlf):
    path.write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))


def main():
    done = skipped = failed = 0
    BACKUP.mkdir(exist_ok=True)
    cache = {}
    for rel, what, marker, old, new in EDITS:
        path = ROOT / rel
        if not path.exists():
            print(f"[MISSING FILE] {rel}: {what}")
            failed += 1
            continue
        text, crlf = cache.get(rel) or read(path)
        if marker in text:
            print(f"[already applied] {rel}: {what}")
            skipped += 1
            cache[rel] = (text, crlf)
            continue
        if old is None:                                   # append
            text = text + ("" if text.endswith("\n") else "\n") + new
        elif old in text:
            text = text.replace(old, new, 1)
        else:
            print(f"[NOT FOUND - skipped] {rel}: {what}  (that code differs from what the patch expects)")
            failed += 1
            cache[rel] = (text, crlf)
            continue
        if not (BACKUP / rel.replace("/", "__")).exists():
            shutil.copy(path, BACKUP / rel.replace("/", "__"))
        cache[rel] = (text, crlf)
        write(path, text, crlf)
        print(f"[ok] {rel}: {what}")
        done += 1

    wf = ROOT / ".github" / "workflows" / "update.yml"
    if wf.exists() and not KEEP_SCHEDULE:
        text, crlf = read(wf)
        new_text, n = re.subn(r'^  schedule:\n    - cron: [^\n]*\n',
                              '  # schedule:   (switched off: scraping runs on this PC, see tools/LOCAL_RUNNER.md; remove the # signs to switch it back on)\n'
                              '  #   - cron: "17 11 * * *"\n', text, count=1, flags=re.M)
        if n:
            shutil.copy(wf, BACKUP / "update.yml")
            write(wf, new_text, crlf)
            print("[ok] .github/workflows/update.yml: GitHub's daily scrape switched OFF (use --keep-github-schedule to keep it)")
            done += 1
        else:
            print("[already off or not found] .github/workflows/update.yml schedule")
    print(f"\n{done} edits applied, {skipped} already applied, {failed} NOT applied. Originals are in {BACKUP.name}/")
    if failed:
        print("Send me the lines marked NOT FOUND (or your current file) and I will adapt the patch.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
