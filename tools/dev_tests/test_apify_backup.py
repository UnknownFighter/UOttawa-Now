"""Patches 11-13 test: whole pipeline with a MOCK Apify server and a FAKE instagrapi (no internet, no cost). python tools/dev_tests/test_apify_backup.py"""
import io, json, os, shutil, sys, tempfile, threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from PIL import Image

SRC = Path(__file__).resolve().parents[2]
tmp = Path(tempfile.mkdtemp()); proj = tmp / "p"
shutil.copytree(SRC, proj, ignore=shutil.ignore_patterns(".git", ".venv", "__pycache__", ".patch1*"))
for f in (proj / "data").glob("*.json"): f.unlink()
shutil.rmtree(proj / "site/data/posters", ignore_errors=True); (proj / "site/data/posters").mkdir()
(proj / "site/data/events.json").unlink(missing_ok=True)

now = datetime.now(timezone.utc)
iso = lambda d: (now - timedelta(days=d)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
soon = (datetime.now() + timedelta(days=3)); day = soon.strftime("%B %d").replace(" 0", " ")
ITEMS = [
 dict(shortCode="AAA1", ownerUsername="uo.ebc", timestamp=iso(1), type="Image", displayUrl="IMG",
      caption=f"Cram study groups! Free cookies 🍪 Join us {day} at 6pm in STM 464. Drop-in, everyone welcome."),
 dict(shortCode="BBB2", ownerUsername="UOFREEGRATUIT", timestamp=iso(2), type="Sidecar", displayUrl="IMG",
      childPosts=[{"displayUrl": "IMG"}], caption=f"Cookie giveaway {day} 2pm at UCU Agora. Free!"),
 dict(shortCode="CCC3", ownerUsername="bioethics.uo", timestamp=iso(1), type="Video", productType="clips",
      caption=f"Your favorite series is back! Our Think About It Thursday series breaks down a new bioethical topic each week. Join us for our gene editing-themed event on {day}! Stay tuned for more details"),
 dict(shortCode="DDD4", ownerUsername="geegeesrec", timestamp=iso(30), type="Image", caption=f"Old post {day} 6pm STM 464"),
 dict(shortCode="EEE5", ownerUsername="nobody.else", timestamp=iso(1), type="Image", caption="not ours"),
]
CALLS = []
class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def _send(self, obj, raw=None, ctype="application/json"):
        b = raw if raw is not None else json.dumps(obj).encode()
        self.send_response(200); self.send_header("Content-Type", ctype); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)
    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0)); body = json.loads(self.rfile.read(n) or b"{}")
        CALLS.append((self.path, body, self.headers.get("Authorization")))
        self._send({"data": {"id": "run1", "defaultDatasetId": "ds1", "status": "READY"}})
    def do_GET(self):
        if self.path.startswith("/v2/actor-runs/"): self._send({"data": {"id": "run1", "defaultDatasetId": "ds1", "status": "SUCCEEDED"}})
        elif self.path.startswith("/v2/datasets/"):
            host = f"http://127.0.0.1:{self.server.server_port}/img.jpg"
            self._send([{**i, **({"displayUrl": host} if i.get("displayUrl") == "IMG" else {}),
                         **({"childPosts": [{"displayUrl": host}]} if i.get("childPosts") else {})} for i in ITEMS])
        else:
            buf = io.BytesIO(); Image.new("RGB", (80, 60), "white").save(buf, "JPEG"); self._send(None, buf.getvalue(), "image/jpeg")
srv = HTTPServer(("127.0.0.1", 0), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
import base64
os.environ.update(APIFY_API_BASE=f"http://127.0.0.1:{srv.server_port}", APIFY_TOKEN="test-token", SKIP_INSTALOADER="1",
                  IG_SESSION_B64=base64.b64encode(json.dumps({"sessionid": "12345%3Aabcdefghijklmnopqrstuvwxyz0123456789"}).encode()).decode())
os.environ.pop("OPENROUTER_API_KEY", None); os.environ.pop("GROQ_API_KEY", None)
sys.path.insert(0, str(proj)); os.chdir(proj)
from pipeline import run, llm_classify
llm_classify.MIN_INTERVAL = {k: 0 for k in getattr(llm_classify, "MIN_INTERVAL", {})}


from types import SimpleNamespace
from pipeline.sources import instagrapi_instagram as igr
import time as _t
_t.sleep = lambda s: None
class LoginRequired(Exception): pass
MODE = {"igr": "fail"}
class FakeClient:
    def user_id_from_username(self, h): return h
    def user_medias_v1(self, uid, amount):
        if MODE["igr"] == "fail": raise LoginRequired("login_required")
        return [SimpleNamespace(code="IGR1" + uid.replace(".", "")[:6], caption_text=f"Cram study groups with free cookies {day} 6pm in STM 464, everyone welcome.",
                taken_at=now - timedelta(hours=5), media_type=1, product_type="feed", thumbnail_url="http://127.0.0.1:%d/img.jpg" % srv.server_port, resources=[])]
seen = {}
igr.make_client = lambda sid: (seen.setdefault("sid", sid), FakeClient())[1]

def check(label, cond):
    print(("PASS " if cond else "FAIL ") + label)
    if not cond: check.bad += 1
check.bad = 0
J = lambda f: json.load(open(f))
def set_state(**kw):
    st = J("data/state.json"); st.update(kw); json.dump(st, open("data/state.json", "w"))
ago = lambda d: (now - timedelta(days=d)).isoformat()

# --- run 1: both free routes fail on day 0 -> Apify must NOT be used yet ---
run.main(); st = J("data/state.json")
check("session id handed to instagrapi is URL-decoded", seen.get("sid", "").startswith("12345:abc"))
check("run 1: no Apify call in the first week", not CALLS)
check("run 1: fail_since recorded for the 25 accounts", len(st.get("fail_since", {})) == 25)
check("run 1: nothing marked as Apify-used", "apify_last_run" not in st)

# --- run 2: failing for 8 days, Apify never used -> exactly one first-scrape Apify run ---
set_state(fail_since={k: ago(8) for k in st["fail_since"]}); run.main(); st = J("data/state.json"); ev = {e["club"]["handle"]: e for e in J("site/data/events.json")["events"]}
check("run 2: ONE Apify run after a week of failures", len(CALLS) == 1 and len(CALLS[0][1]["directUrls"]) == 25)
check("run 2: Apify run recorded in state", "apify_last_run" in st)
check("run 2: cram/cookies events created", "uo.ebc" in ev and "uofreegratuit" in ev)
check("run 2: weekly 'series' teaser is not an event", "bioethics.uo" not in ev)
check("run 2: failures cleared for read accounts", not st.get("fail_since"))

# --- run 3: failing 8 days again, but Apify ran yesterday -> no second run ---
CALLS.clear(); acc = J("data/state.json")["accounts"]
for k in acc: acc[k]["last_ok"] = ago(8)
set_state(accounts=acc, fail_since={k: ago(8) for k in acc}, apify_last_run=ago(1)); run.main()
check("run 3: Apify NOT used again within a week", not CALLS)

# --- run 4: last Apify run 8 days ago -> one run, with a date window ---
set_state(fail_since={k: ago(8) for k in acc}, apify_last_run=ago(8), accounts=acc); run.main()
check("run 4: one Apify run with a date window <= 14 days", len(CALLS) == 1 and CALLS[0][1].get("onlyPostsNewerThan") == "9 days")

# --- run 5: only 3 days of failure -> not used; then FORCE ---
CALLS.clear(); set_state(fail_since={k: ago(3) for k in acc}, apify_last_run=ago(20), accounts=acc); run.main()
check("run 5: 3 days of failure is not enough", not CALLS)
os.environ["APIFY_FORCE"] = "1"; set_state(apify_last_run=ago(1)); run.main(); del os.environ["APIFY_FORCE"]
check("run 5b: the manual 'use Apify now' box skips the waiting rules", len(CALLS) == 1)

# --- run 6: instagrapi works -> Apify never touched, accounts ok ---
CALLS.clear(); MODE["igr"] = "ok"; set_state(fail_since={}, apify_last_run=ago(30)); run.main()
st2 = J("site/data/status.json")
check("run 6: instagrapi read the accounts, no Apify call", not CALLS and st2["accounts"]["instagram:uo.ebc"]["ok"] and "instagrapi" in st2["accounts"]["instagram:uo.ebc"].get("note", ""))

# --- run 7: no session secret -> instagrapi silently skipped ---
CALLS.clear(); MODE["igr"] = "fail"; del os.environ["IG_SESSION_B64"]; set_state(fail_since={}, apify_last_run=ago(1)); run.main()
check("run 7: no session secret, no token needed for a skip, no Apify (ran yesterday)", not CALLS)
print("\nFAILED CHECKS:", check.bad); sys.exit(1 if check.bad else 0)
