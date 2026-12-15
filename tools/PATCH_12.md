# Patch 12 - logged-in session (your own Instagram account), plus the official Instaloader 4.16.1

**What other projects do:** they never put the password in GitHub. They log in once on their own PC, save the *session* (the login cookies),
store that as a GitHub secret, and the scheduled job reuses it. Instaloader's own docs say session files rarely expire and that repeated
logins are what trigger Instagram's security checks. This patch does exactly that.

**Why your earlier logged-in tests failed:** a library bug, not (as far as I can tell) your account. Instagram changed its endpoints at the end of
October 2026; Instaloader's maintainers confirm logged-in post fetching and the login check (`Not logged in` after `--load-cookies`) were broken until 4.16 / 4.16.1 (Nov 29).
4.16.1 is on PyPI now, and this patch switches to it.

## Steps
1. `python tools/apply_patch_12.py` (after patch 11), then `pip install -r requirements.txt` in your venv.
2. In a normal Firefox window, log in at instagram.com with your scraping account.
3. `python tools/make_session.py YOUR_USERNAME`  -> checks Instagram accepts the login and writes `ig_session.b64`.
4. **Test on your PC first:** `python tools/test_session.py YOUR_USERNAME` -> should list posts and pictures for 3 accounts.
   If this fails at home, GitHub will not work either, and the output tells us what to fix.
5. GitHub -> Settings -> Secrets and variables -> Actions: **Secret** `IG_SESSION_B64` = the text of `ig_session.b64`; **Variable** `IG_USERNAME` = your username;
   remove the variable `SKIP_INSTALOADER` (or leave it empty) so the session route is tried. Delete `ig_session.b64`. Do not click "Log out" in Firefox.
6. Commit, push, run the workflow. In `status.json` each account's note says `logged in as <you> (saved session)` when it works.

## What can still go wrong (not testable from here)
* Instagram may drop a session that suddenly appears from GitHub's datacenter network. Then the note says the session is no longer valid, the run falls back to the Apify backup (patch 11), and nothing is lost.
* Logged-in accounts can hit rate limits sooner than anonymous visitors. The adapter keeps its slow pace and stops the run if Instagram says "slow down".
* A new session is needed whenever Instagram ends it: repeat steps 2-5.
