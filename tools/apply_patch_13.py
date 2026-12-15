"""Patch 13 - run from the PROJECT FOLDER (after patches 11 and 12):   python tools/apply_patch_13.py
New order of tries for Instagram, every day:  Instaloader (free)  ->  instagrapi (free, same saved session)  ->  Apify (paid) ONLY when an account
failed on both free routes for 7+ days in a row AND Apify has not run in the last 7 days (so at most one Apify run a week).
A manual run with "Use Apify now" ticked skips the waiting rules once.
Edits (originals copied to .patch13_backup/; running twice does nothing; a block that is not found is reported and skipped):
  pipeline/run.py (the fallback chain + failure tracking), .github/workflows/update.yml (the tick box), requirements.txt (instagrapi),
  pipeline/sources/apify_instagram.py (replaced by the weekly version), pipeline/sources/instagrapi_instagram.py (new)."""
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKUP = ROOT / ".patch13_backup"

EDITS = [
 ("pipeline/run.py",
  '''            if plat == "instagram":                   # paid backup, only for accounts the free route could not read
                from .sources import apify_instagram
                results = apify_instagram.rescue(jobs, results)
''',
  '''            if plat == "instagram":                   # fallbacks, in this order: instagrapi (free), then Apify (paid, at most once a week)
                from .sources import apify_instagram, instagrapi_instagram
                results = instagrapi_instagram.rescue(jobs, results)
                apify_instagram.track_failures(jobs, results, state, now)
                results = apify_instagram.rescue(jobs, results, state, now)
                storage.write_json(ROOT / "data" / "state.json", state)     # remember "Apify was used today" even if the run crashes later
'''),
 ("pipeline/run.py",
  '''                                               "last_ok": now.isoformat()}
''',
  '''                                               "last_ok": now.isoformat()}
                    state.get("fail_since", {}).pop(skey, None)
'''),
 (".github/workflows/update.yml",
  '''  workflow_dispatch:               # lets you press "Run workflow" by hand
''',
  '''  workflow_dispatch:               # lets you press "Run workflow" by hand
    inputs:
      force_apify:
        description: "Use the paid Apify backup now (skips the one-week waiting rules once; still capped by APIFY_MAX_USD)"
        type: boolean
        default: false
'''),
 (".github/workflows/update.yml", "          APIFY_TOKEN: ${{ secrets.APIFY_TOKEN }}",
  "          APIFY_FORCE: ${{ inputs.force_apify && '1' || '' }}      # only true when you tick the box on a manual run\n          APIFY_TOKEN: ${{ secrets.APIFY_TOKEN }}"),
 ("requirements.txt", "instaloader==4.16.1\n",
  "instaloader==4.16.1\n# Second free route (Instagram mobile API); uses the same saved session. Pinned to a release older than 14 days.\ninstagrapi==3.2.22\n"),
]
MARK = {"pipeline/run.py": "instagrapi_instagram", ".github/workflows/update.yml": "force_apify", "requirements.txt": "instagrapi=="}


def main():
    src = ROOT / "tools" / "patch13_files"
    if not (src / "apify_instagram.py").exists():
        print("NOT FOUND: tools/patch13_files (unzip the whole patch into the project folder first)"); return
    BACKUP.mkdir(exist_ok=True)
    cur = ROOT / "pipeline" / "sources" / "apify_instagram.py"
    if cur.exists():
        shutil.copy2(cur, BACKUP / "pipeline__sources__apify_instagram.py")
    for name in ("apify_instagram.py", "instagrapi_instagram.py"):
        (ROOT / "pipeline" / "sources" / name).write_bytes((src / name).read_bytes())
        print(f"OK    pipeline/sources/{name} (replaced/new)")
    for rel in MARK:
        path = ROOT / rel
        raw = path.read_bytes()
        crlf = b"\r\n" in raw
        text = raw.decode("utf-8").replace("\r\n", "\n")
        original, n_ok = text, 0
        if MARK[rel] in text:
            print(f"SKIP  {rel}: already applied"); continue
        for f, old, new in [e for e in EDITS if e[0] == rel]:
            if text.count(old) != 1:
                print(f"NOT FOUND  {rel}: {old.strip()[:70]!r}  (found {text.count(old)} times)"); continue
            text = text.replace(old, new); n_ok += 1
        if text != original:
            shutil.copy2(path, BACKUP / rel.replace("/", "__"))
            path.write_bytes((text.replace("\n", "\r\n") if crlf else text).encode("utf-8"))
        print(f"OK    {rel}: {n_ok} edit(s)")
    print("\nDone. Next: pip install -r requirements.txt, commit + push (see tools/PATCH_13.md).")


if __name__ == "__main__":
    main()
