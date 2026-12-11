# Running the scraper on your own PC (patch 10)

**Why:** Instagram shows a login wall to GitHub's servers (every account failed there), but it accepts your home connection
(all 25 accounts worked from your PC). So the scraping + OCR + category step now runs on your PC; the result is pushed to GitHub,
which redeploys the website automatically (any push touching `site/**` redeploys, without scraping).

## One-time setup (about 15 minutes)

1. **Apply the patch** (project folder, venv active):
   ```
   python tools/apply_patch_10.py
   git add .
   git commit -m "Patch 10: announcements filter, skip log, catch-up, local runner"
   git push
   ```
   (Wait until no GitHub workflow is running before you push. If the script prints `NOT FOUND`, send me those lines.)
2. **Install Tesseract (the OCR program)**: https://github.com/UB-Mannheim/tesseract/wiki — in the installer tick the **French** language data.
   The code finds `C:\Program Files\Tesseract-OCR\tesseract.exe` by itself; elsewhere set `setx TESSERACT_CMD "full\path\tesseract.exe"`.
   Check in a NEW PowerShell window: `& "C:\Program Files\Tesseract-OCR\tesseract.exe" --list-langs` shows `eng` and `fra`.
   Without Tesseract the run still works but poster text is ignored (many events only list date/place on the poster!).
3. **Give the PC your OpenRouter key** (type it yourself; never paste it in a chat or a file):
   ```
   setx OPENROUTER_API_KEY "paste-your-key-here"
   ```
   Close and reopen PowerShell/VS Code afterwards. Optional: `setx OPENROUTER_MODEL "model-one:free,model-two:free"`.
4. **Test by hand** (the first run catches up on missed posts, so it can take 10-40 minutes; Instagram is polled slowly on purpose):
   ```
   powershell -NoProfile -ExecutionPolicy Bypass -File tools\run_local.ps1
   ```
   You should see `[instagram:...] ok` lines, `done: N events saved`, and `Data pushed`. Everything is also saved in `local_run.log`
   (not uploaded to GitHub).
5. **Schedule it** (Windows Task Scheduler): Start menu -> *Task Scheduler* -> *Create Task...* (not "Basic")
   * General: name `UOttawa Now scrape`, choose *Run only when user is logged on*.
   * Triggers -> New -> *Daily*, e.g. 07:00.
   * Actions -> New -> *Start a program*:
     Program/script: `powershell.exe`
     Add arguments: `-NoProfile -ExecutionPolicy Bypass -File "C:\Users\temp_\OneDrive\Desktop\UOttawa Now\uottawa-events\tools\run_local.ps1"`
     Start in: `C:\Users\temp_\OneDrive\Desktop\UOttawa Now\uottawa-events`
   * Conditions: tick *Wake the computer to run this task* (and untick "Start only if on AC power" on a laptop).
   * Settings: tick *Run task as soon as possible after a scheduled start is missed*.
   * Right-click the task -> *Run* to test it.

## What a run does
`git pull` -> scrape (only new posts; an account that failed for days automatically goes back up to 21 days to catch up) -> OCR ->
events -> categories -> `git push` of `data/` and `site/data/` -> GitHub redeploys the site.
The PC has to be on and awake at the scheduled time (or it runs as soon as possible afterwards).

## "Why wasn't this post an event?"
Every run writes `data/skipped_posts.json` (newest 200 skipped posts with the reason: no date found, announcement pattern, ...).
Read it with `python tools/show_skipped.py` (or `python tools/show_skipped.py bioethics.uo`). `site/data/status.json` also lists, per
account, how many posts were read / new / skipped.

## If something goes wrong
| Symptom in `local_run.log` | What to do |
|---|---|
| `git pull failed` / `git push failed` | Fix the Git message by hand (usually: commit or discard local edits), then run the script again |
| `Virtual environment not found` | Run the script from the project's `tools` folder; check that `.venv` exists in the project folder |
| `FAILED: ... LoginRequired...` on the first accounts | Instagram refused this connection too: wait a few hours; do not retry repeatedly |
| `Instagram asked us to slow down ...` | Normal safety stop: the next run continues (accounts cut short are repeated) |
| `OCR failed (is Tesseract installed?)` | Install Tesseract (step 2) |
| `categories: ... by keywords` only | `OPENROUTER_API_KEY` is not visible: redo step 3 and reopen the terminal |

## GitHub's own daily scrape
`apply_patch_10.py` switches the schedule in `.github/workflows/update.yml` OFF, because it would fail, and because its "save data"
step could overwrite data your PC just pushed. The workflow still deploys the site on every push. To switch it back on later,
remove the two `#` signs in front of `schedule:` and `- cron:` (or run the patch with `--keep-github-schedule`).
