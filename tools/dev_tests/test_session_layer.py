"""Patch 12 test: the optional logged-in session layer (no network). python tools/dev_tests/test_session_layer.py"""
import base64, json, os, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import instaloader
from pipeline.sources import instagram as ig
bad = 0
def check(label, cond):
    global bad
    print(("PASS " if cond else "FAIL ") + label); bad += (not cond)
def fresh(env, who):
    for k in ("IG_USERNAME", "IG_SESSION_B64"): os.environ.pop(k, None)
    os.environ.update(env); ig._loader = None; ig._session_note = None
    instaloader.Instaloader.test_login = lambda self: who
    return ig._get_loader()
cookies = {"sessionid": "S", "csrftoken": "C", "ds_user_id": "42", "mid": "M"}
blob = base64.b64encode(json.dumps(cookies).encode()).decode()

L = fresh({}, None); check("no secrets: anonymous, no note", ig._session_note is None and L.context.username is None)
L = fresh({"IG_USERNAME": "club", "IG_SESSION_B64": blob}, "club")
check("valid session: logged in", L.context.username == "club" and "logged in as club" in ig._session_note and L.context.user_id == "42")
L = fresh({"IG_USERNAME": "Club", "IG_SESSION_B64": blob}, "club"); check("username compared case-insensitively", "logged in" in ig._session_note)
L = fresh({"IG_USERNAME": "club", "IG_SESSION_B64": blob}, None)
check("rejected session: anonymous + clear note, cookies dropped", "no longer valid" in ig._session_note and L.context.username is None and not L.context._session.cookies.get_dict())
L = fresh({"IG_USERNAME": "club", "IG_SESSION_B64": blob}, "someone_else"); check("wrong account name rejected", "no longer valid" in ig._session_note)
L = fresh({"IG_USERNAME": "club", "IG_SESSION_B64": "not-base64!!"}, "club"); check("garbage secret: no crash, note", "could not be used" in ig._session_note and "S" not in ig._session_note)
L = fresh({"IG_USERNAME": "club", "IG_SESSION_B64": base64.b64encode(b'{"mid":"x"}').decode()}, "club"); check("cookies without csrftoken: no crash", "could not be used" in ig._session_note)
check("note never contains cookie values", all(v not in (ig._session_note or "") for v in ("sessionid", "csrftoken")))
print("FAILED CHECKS:", bad); sys.exit(1 if bad else 0)
