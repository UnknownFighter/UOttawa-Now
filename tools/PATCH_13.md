# Patch 13 - free routes first, Apify only as a once-a-week last resort

Apply AFTER patches 11 and 12 (same zip): `python tools/apply_patch_13.py`, then `pip install -r requirements.txt`, commit, push.
This replaces the "Apify every day" behaviour of patch 11.

## What happens on every daily run
1. **Instaloader** reads each account (free, uses your saved session if you made one with patch 12).
2. Accounts it could not read go to **instagrapi** (free, Instagram's mobile API). It reuses the *same* `IG_SESSION_B64` secret, so there is nothing new to set up.
   If that secret does not exist, this step is skipped.
3. **Apify (paid)** is used only when BOTH of these are true:
   * the account has failed on both free routes for **7 or more days in a row** (tracked in `data/state.json` under `fail_since`), and
   * Apify has not been used in the **last 7 days** (`apify_last_run` in `data/state.json`).

   So Apify can run at most once a week, as one batched run, capped at $1 (`APIFY_MAX_USD`), reading at most 14 days back (`APIFY_MAX_DAYS`).
   The log says why it was or was not used, for example "not used yet: 25 accounts are failing, the longest for 2.1 days (waiting for 7 days)".
4. When any route reads an account again, its failure counter resets.

## Your one manual control
GitHub -> Actions -> Run workflow -> tick **"Use the paid Apify backup now"**. That skips the two waiting rules for that run only (cap still applies, and it counts as the week's Apify run).
Use it once now if you want events on the site before the first week is over (about $0.9 for the first full read of 25 accounts, estimated).

## Settings (all optional, Variables tab)
`APIFY_AFTER_DAYS` (7), `APIFY_EVERY_DAYS` (7), `APIFY_MAX_DAYS` (14), `APIFY_MAX_USD` (1.0), `SKIP_INSTAGRAPI` (set to 1 to turn the instagrapi step off).

## Honest limits
* instagrapi's own documentation says Instagram flags datacenter IPs (GitHub's servers) on first contact, so it may fail on GitHub just like Instaloader. It costs nothing, so it is only a free extra chance.
* The sessionid is passed to instagrapi in its URL-decoded form (123:abc... instead of 123%3Aabc...). I could not test that against Instagram. `python tools/test_session.py YOUR_USERNAME` (updated) tests BOTH routes from your PC, so run it first.
* Instagram may also treat a mobile-API login from a browser session as unusual. Use a throwaway account only (as you do).
