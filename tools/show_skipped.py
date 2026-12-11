"""Why did a post NOT become an event?   python tools/show_skipped.py [handle]
Reads data/skipped_posts.json (written by every run). Shows the newest posts first with the reason."""
import json
import sys
from pathlib import Path

path = Path(__file__).resolve().parent.parent / "data" / "skipped_posts.json"
if not path.exists():
    sys.exit("data/skipped_posts.json does not exist yet: run the pipeline once after applying patch 10.")
rows = json.loads(path.read_text(encoding="utf-8"))
only = sys.argv[1].lstrip("@").lower() if len(sys.argv) > 1 else None
n = 0
for key, v in rows.items():
    if only and v.get("handle", "").lower() != only:
        continue
    n += 1
    print(f"{v.get('posted_at','')[:10]}  @{v.get('handle')}\n   reason: {v.get('reason')}\n   text:   {v.get('text')}\n   link:   {v.get('url')}\n")
print(f"{n} skipped posts shown (the file keeps the newest 200).")
