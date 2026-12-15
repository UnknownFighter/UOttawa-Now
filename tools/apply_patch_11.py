"""Patch 11 - run from the PROJECT FOLDER:   python tools/apply_patch_11.py
Puts scraping back on GitHub: free Instaloader first, then a cheap, capped, one-run-a-day Apify backup for the accounts it cannot read.
Changes (exact-text edits in YOUR files; originals are copied to .patch11_backup/; running it twice does nothing):
  * pipeline/sources/apify_instagram.py (new file, copied from tools/patch11_files/)
  * pipeline/run.py       : calls the backup for accounts that failed; no 4-8 s pause when the free route is switched off
  * pipeline/sources/instagram.py : SKIP_INSTALOADER switch
  * pipeline/extract.py   : a post about a WEEKLY SERIES with no time and no place (e.g. 'Think About It Thursday') is not an event
  * .github/workflows/update.yml : daily GitHub schedule back ON + APIFY_TOKEN / APIFY_MAX_USD / SKIP_INSTALOADER settings
If a block is not found (you changed that code) the script says NOT FOUND and skips ONLY that edit."""
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKUP = ROOT / ".patch11_backup"

EDITS = [
 ("pipeline/run.py",
  '''            for acct, skey, first, lim in jobs:\n                res = results.get(acct["handle"])''',
  '''            if plat == "instagram":                   # paid backup, only for accounts the free route could not read\n                from .sources import apify_instagram\n                results = apify_instagram.rescue(jobs, results)\n            for acct, skey, first, lim in jobs:\n                res = results.get(acct["handle"])'''),
 ("pipeline/run.py", "import hashlib\nimport random\n", "import hashlib\nimport os\nimport random\n"),
 ("pipeline/run.py", "                    time.sleep(random.uniform(4, 8))\n",
  '                    if not os.environ.get("SKIP_INSTALOADER"):         # nothing was requested, so no pause is needed\n                        time.sleep(random.uniform(4, 8))\n'),
 ("pipeline/sources/instagram.py", "import random\nimport time\n", "import os\nimport random\nimport time\n"),
 ("pipeline/sources/instagram.py", "    if _blocked:\n        raise RuntimeError(_blocked)\n",
  '    if os.environ.get("SKIP_INSTALOADER"):          # set on GitHub, where Instagram always shows its login wall\n        raise RuntimeError("free Instaloader route switched off (SKIP_INSTALOADER)")\n    if _blocked:\n        raise RuntimeError(_blocked)\n'),
 ("pipeline/extract.py", "def _non_event_match(text, has_time, has_location):",
  'SERIES_RE = re.compile(r"\\b(?:series|serie|serial)\\b")\nWEEKLY_RE = re.compile(r"\\b(?:each|every|chaque) (?:week|semaine)\\b|\\bweekly\\b|\\bhebdo\\w*")\n\n\ndef _non_event_match(text, has_time, has_location):'),
 ("pipeline/extract.py", "    m = NON_EVENT_RE.search(n)\n    if m and not (has_time and has_location):",
  '    if (SERIES_RE.search(n) and WEEKLY_RE.search(n) and not has_time and not has_location\n            and not EVENT_CUE_RE.search(n)):           # "our weekly ... series" teaser, no time, no place\n        return "announcement: a weekly series described without a time or place"\n    m = NON_EVENT_RE.search(n)\n    if m and not (has_time and has_location):'),
 (".github/workflows/update.yml",
  '  # schedule:   (switched off: scraping runs on this PC, see tools/LOCAL_RUNNER.md; remove the # signs to switch it back on)\n  #   - cron: "17 11 * * *"\n',
  '  schedule:\n    - cron: "17 11 * * *"          # once a day (11:17 UTC = about 06:17 in Ottawa)\n'),
 (".github/workflows/update.yml",
  "          LLM_MAX_CALLS: ${{ vars.LLM_MAX_CALLS }}            # optional: empty = default (45 per run)\n",
  "          LLM_MAX_CALLS: ${{ vars.LLM_MAX_CALLS }}            # optional: empty = default (45 per run)\n          APIFY_TOKEN: ${{ secrets.APIFY_TOKEN }}             # paid backup for Instagram; no token = no backup, no cost\n          APIFY_MAX_USD: ${{ vars.APIFY_MAX_USD }}            # optional: spending cap per Apify run (default 1.0)\n          SKIP_INSTALOADER: ${{ vars.SKIP_INSTALOADER }}      # optional: set to 1 to go straight to the backup (saves ~1 min)\n"),
]
DONE_MARK = {"pipeline/run.py": "apify_instagram.rescue", "pipeline/sources/instagram.py": "SKIP_INSTALOADER",
             "pipeline/extract.py": "WEEKLY_RE", ".github/workflows/update.yml": "APIFY_TOKEN"}


def main():
    new = ROOT / "tools" / "patch11_files" / "apify_instagram.py"
    dest = ROOT / "pipeline" / "sources" / "apify_instagram.py"
    if not new.exists():
        print("NOT FOUND: tools/patch11_files/apify_instagram.py (unzip the whole patch into the project folder first)"); return
    BACKUP.mkdir(exist_ok=True)
    dest.write_bytes(new.read_bytes()); print("OK    pipeline/sources/apify_instagram.py (new)")
    for rel in DONE_MARK:
        path = ROOT / rel
        raw = path.read_bytes()
        crlf = b"\r\n" in raw
        text = raw.decode("utf-8").replace("\r\n", "\n")
        original, n_ok = text, 0
        for f, old, newtxt in [e for e in EDITS if e[0] == rel]:
            if newtxt in text and old != newtxt and newtxt.strip() in text:
                print(f"SKIP  {rel}: already applied ({old.strip()[:40]!r})"); continue
            if text.count(old) != 1:
                print(f"NOT FOUND  {rel}: {old.strip()[:70]!r}  (found {text.count(old)} times)"); continue
            text = text.replace(old, newtxt); n_ok += 1
        if text != original:
            shutil.copy2(path, BACKUP / rel.replace("/", "__"))
            path.write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))
        print(f"OK    {rel}: {n_ok} edit(s)")
    print("\nDone. Next: commit + push, add the APIFY_TOKEN secret on GitHub, run the workflow once by hand (see tools/PATCH_11.md).")


if __name__ == "__main__":
    main()
