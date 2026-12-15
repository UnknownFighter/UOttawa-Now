# Patch 11 - scraping back on GitHub (free route first, capped paid backup)

**Why:** Instagram shows its login wall to GitHub's servers, so the free Instaloader route cannot work there (it only works from a home PC).
The only GitHub-hosted route that has worked for this project is Apify. This patch keeps Instaloader as the free first try, and uses Apify
only for accounts Instaloader could not read: ONE run per day, only posts since the last good run, each run capped by Apify itself.

## Steps (about 10 minutes)
1. Unzip the patch into the project folder, then: `python tools/apply_patch_11.py` (prints OK / SKIP / NOT FOUND per edit; backups in `.patch11_backup/`).
2. Apify: console.apify.com -> Settings -> API & integrations -> create a NEW token (revoke the old one). GitHub repo -> Settings -> Secrets and variables ->
   Actions -> **Secrets** -> New secret `APIFY_TOKEN` (never paste it in a chat or a file).
3. Same page, **Variables** tab -> `SKIP_INSTALOADER` = `1` (Instaloader never works on GitHub, this saves about a minute per run). Optional: `APIFY_MAX_USD` (default 1.0 per run).
4. `git add .`, commit, `git pull --rebase origin main`, `git push` (no workflow running). If the Windows scheduled task from patch 10 exists, disable it:
   two writers (GitHub + your PC) can overwrite each other's data.
5. GitHub -> Actions -> "Update events and deploy site" -> Run workflow. This first run reads 15 posts for each of the 25 accounts (roughly 375 results, about $0.9 at $2.30 per 1,000).
6. Check `site/data/status.json` (every account should say `ok`, with a note "read through the Apify backup") and `python tools/show_skipped.py` for posts that were not turned into events.

## Cost notes (estimates, not measured)
Apify's official actor is listed at $2.30 per 1,000 results. After the first run only recent posts are read, so a few dozen results a day at most: roughly $1-4 a month, against the $5 monthly free credit.
Other (community) actors list lower prices; set `APIFY_ACTOR` to try one, but I have not tested them.
