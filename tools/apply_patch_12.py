"""Patch 12 - run from the PROJECT FOLDER (after patch 11):   python tools/apply_patch_12.py
  * requirements.txt : Instaloader 4.16.1 (official release, Nov 29 2026) instead of the pull-request commit
  * sources/instagram.py : OPTIONAL logged-in session from the GitHub secret IG_SESSION_B64 (+ variable IG_USERNAME); no password anywhere
  * update.yml : passes those two settings to the scraper
  * .gitignore : ignores ig_session.b64 and *.session
  * tools/make_session.py (turn your Firefox login into the secret), tools/test_session.py (check it on your PC first)
Originals are copied to .patch12_backup/. Running it twice does nothing. A block that is not found is reported and skipped."""
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKUP = ROOT / ".patch12_backup"

EDITS = [
 ("requirements.txt",
  '# Instaloader with pull request #2807 (reads posts without login). Pinned to this exact commit so it never changes under us.\n# Replace by a plain "instaloader" once a release newer than 4.16 includes the fix.\ninstaloader @ git+https://github.com/instaloader/instaloader.git@47377e419e9606c023ffd4c4415409465b48bb4c\n',
  '# Instaloader 4.16.1 (Nov 29, 2026) is the official release that contains the fixes we used to take from a pull request:\n# reading posts without login AND working logged-in sessions (login check, post metadata).\ninstaloader==4.16.1\n'),
 ("pipeline/sources/instagram.py", "import os\nimport random\nimport time\n", "import base64\nimport json\nimport os\nimport random\nimport time\n"),
 ("pipeline/sources/instagram.py", "_loader = None\n_blocked = None",
  "_loader = None\n_session_note = None        # what happened with the optional logged-in session (shown in status.json, never the cookies themselves)\n_blocked = None"),
 ("pipeline/sources/instagram.py",
  'def _get_loader():\n    """One shared anonymous Instaloader. (To use a logged-in session in the future: load it here.)"""\n    global _loader\n    if _loader is None:\n        import instaloader\n        _loader = instaloader.Instaloader(\n            download_pictures=False, download_videos=False, download_video_thumbnails=False,\n            download_geotags=False, download_comments=False, save_metadata=False, compress_json=False,\n            quiet=True, max_connection_attempts=2, request_timeout=30)\n    return _loader\n',
  '''def _use_session(L):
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
'''),
 ("pipeline/sources/instagram.py", '    return {"avatar_url": None, "partial": partial, "note": note}, posts',
  '    if _session_note and not note:\n        note = _session_note\n    return {"avatar_url": None, "partial": partial, "note": note}, posts'),
 (".github/workflows/update.yml", "          APIFY_TOKEN: ${{ secrets.APIFY_TOKEN }}",
  "          IG_USERNAME: ${{ vars.IG_USERNAME }}                # optional logged-in session (see tools/PATCH_12.md); no password is ever used\n          IG_SESSION_B64: ${{ secrets.IG_SESSION_B64 }}\n          APIFY_TOKEN: ${{ secrets.APIFY_TOKEN }}"),
 (".gitignore", "local_run.log\n", "local_run.log\nig_session.b64\n*.session\n"),
]
MARK = {"requirements.txt": "instaloader==4.16.1", "pipeline/sources/instagram.py": "_use_session", ".github/workflows/update.yml": "IG_SESSION_B64", ".gitignore": "ig_session.b64"}


def main():
    BACKUP.mkdir(exist_ok=True)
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
    print("\nDone. Next: pip install -r requirements.txt, then follow tools/PATCH_12.md.")


if __name__ == "__main__":
    main()
