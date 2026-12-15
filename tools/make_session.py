"""Turns the Instagram login that Firefox already has into a GitHub secret (NO password is read or typed anywhere).

Run on YOUR PC, in the project folder:   python tools/make_session.py YOUR_INSTAGRAM_USERNAME
Before: log in to instagram.com in a NORMAL (not private) Firefox window with the scraping account.
It reads Firefox's cookie file, checks that Instagram accepts the login, and writes ig_session.b64 (ignored by Git).
Then: copy the file's text into the GitHub secret IG_SESSION_B64, delete the file, and do NOT click 'Log out' in Firefox
(logging out ends the session). The file is as powerful as your password: never send it to anyone or to a chat."""
import base64
import json
import os
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def firefox_cookie_files():
    base = [Path(os.environ.get("APPDATA", "")) / "Mozilla/Firefox/Profiles", Path.home() / ".mozilla/firefox",
            Path.home() / "Library/Application Support/Firefox/Profiles"]
    files = [f for b in base if b.is_dir() for f in b.glob("*/cookies.sqlite")]
    return sorted(files, key=lambda f: f.stat().st_mtime, reverse=True)


def read_instagram_cookies(cookie_file):
    conn = sqlite3.connect(f"file:{cookie_file}?immutable=1", uri=True)     # read-only, works while Firefox is open
    try:
        rows = conn.execute(
            "SELECT name, value FROM moz_cookies WHERE host = 'instagram.com' OR host LIKE '%.instagram.com'"
        ).fetchall()
    finally:
        conn.close()
    return dict(rows)


def main():
    if len(sys.argv) != 2:
        sys.exit("Usage: python tools/make_session.py YOUR_INSTAGRAM_USERNAME")
    user = sys.argv[1].lstrip("@")
    cookies = None
    for f in firefox_cookie_files():
        c = read_instagram_cookies(f)
        if c.get("sessionid") and c.get("csrftoken") and c.get("ds_user_id"):
            cookies = c
            print(f"Found an Instagram login in the Firefox profile: {f.parent.name}")
            break
    if not cookies:
        sys.exit("No Instagram login found in Firefox. Log in at instagram.com in a normal Firefox window first, then run this again.")
    import instaloader
    L = instaloader.Instaloader(quiet=True, max_connection_attempts=1)
    L.load_session(user, cookies)
    who = L.test_login()
    if not who:
        sys.exit("Instagram did not accept that login (expired or logged out?). Log in again in Firefox and retry.")
    if who.lower() != user.lower():
        sys.exit(f"That Firefox login belongs to '{who}', not '{user}'. Use the right account name or log in with the right account.")
    out = ROOT / "ig_session.b64"
    out.write_text(base64.b64encode(json.dumps(cookies).encode()).decode(), encoding="ascii")
    print(f"OK: Instagram accepts the login of {who}.\nWrote {out.name} ({out.stat().st_size} characters).")
    print("Next: open it, copy ALL the text, GitHub > Settings > Secrets and variables > Actions > New secret > IG_SESSION_B64,")
    print(f"      then add a VARIABLE (Variables tab) IG_USERNAME = {who}. Finally delete {out.name}.")


if __name__ == "__main__":
    main()
