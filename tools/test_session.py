"""Check, from YOUR PC, that the saved session really reads posts through BOTH free routes (run it BEFORE using GitHub):
    python tools/test_session.py YOUR_INSTAGRAM_USERNAME [handle1 handle2 ...]
Reads ig_session.b64 (made by tools/make_session.py). Prints how many posts/pictures each account gave. Nothing is saved."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
if len(sys.argv) < 2:
    sys.exit(__doc__)
os.environ["IG_USERNAME"] = sys.argv[1].lstrip("@")
os.environ["IG_SESSION_B64"] = (ROOT / "ig_session.b64").read_text(encoding="ascii").strip()
from pipeline.sources import instagram   # noqa: E402

handles = sys.argv[2:] or ["uo.ebc", "mtlbsauo", "bioethics.uo"]
print("== Route 1: Instaloader (logged-in session)")
for handle in handles:
    try:
        info, posts = instagram.fetch({"handle": handle}, 3, True)
        print(f"{handle}: {len(posts)} posts, pictures per post {[len(p.image_urls) for p in posts]}, "
              f"caption lengths {[len(p.caption) for p in posts]}, note: {info.get('note')}")
    except Exception as e:
        print(f"{handle}: FAILED {type(e).__name__}: {str(e)[:200]}")

print("\n== Route 2: instagrapi (same session)")
try:
    from pipeline.sources import instagrapi_instagram as igr   # noqa: E402
    cl = igr.make_client(igr.session_id())
except Exception as e:
    sys.exit(f"instagrapi could not log in with the saved session: {type(e).__name__}: {str(e)[:200]}")
for handle in handles:
    try:
        info, posts = igr.fetch_account(cl, {"handle": handle}, 3, True)
        print(f"{handle}: {len(posts)} posts, pictures per post {[len(p.image_urls) for p in posts]}, caption lengths {[len(p.caption) for p in posts]}")
    except Exception as e:
        print(f"{handle}: FAILED {type(e).__name__}: {str(e)[:200]}")
