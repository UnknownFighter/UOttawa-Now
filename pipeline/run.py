"""
THE MAIN SCRIPT.   python -m pipeline.run            (real scrape)
                   python -m pipeline.run --demo     (fake posts -> site/data/events.demo.json)

Flow:  read config -> fetch posts (all accounts at once) -> OCR -> extract event -> update/merge
       -> save poster picture -> delete expired events -> write site/data/events.json
"""
import hashlib
import os
import random
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml

from . import dates, details, extract, llm_classify, ocr, storage, updates
from .merge import merge_events
from . import terms as terms_mod
from .sources import get_source

ROOT = Path(__file__).resolve().parent.parent
EVENTS_FILE = ROOT / "site" / "data" / "events.json"
POSTERS = ROOT / "site" / "data" / "posters"


def save_poster(post, event_id):
    """Keep the first picture of the post (usually the poster) so the site can show it."""
    if not post.image_urls:
        return None
    name = hashlib.sha1(event_id.encode()).hexdigest()[:12] + ".jpg"
    if not (POSTERS / name).exists():
        storage.save_image(post.image_urls[0], POSTERS / name)
    return f"data/posters/{name}" if (POSTERS / name).exists() else None


def process_post(post, account, ctx):
    """Handle one post. Returns 'new', 'updated' or None."""
    cfg, tz = ctx["cfg"], ctx["tz"]
    key = f"{post.platform}:{post.post_id}"
    rec = ctx["posts"].get(key)
    h = hashlib.sha1((post.caption or "").encode("utf-8")).hexdigest()
    if rec and rec["hash"] == h:
        return None                                   # unchanged since last run: skip (no OCR needed)
    ocr_text = rec["ocr"] if rec else ocr.ocr_post(post)
    raw = (post.caption or "") + "\n" + ocr_text
    t = dates.norm(raw)
    ref = post.taken_at.astimezone(tz).date()
    entry = {"hash": h, "ocr": ocr_text, "event_id": None, "seen": ctx["now"].date().isoformat()}
    ctx["posts"][key] = entry
    if rec and rec.get("update"):                     # an update post that was edited: don't apply twice
        entry.update(update=True, event_id=rec["event_id"])
        return None

    kind = updates.find_kind(t)                       # cancelled / rescheduled / room change?
    if kind:
        target = updates.match_event(ctx["events"], post, t, ref, ctx["now"])
        if target:
            updates.apply(target, kind, post, raw, t, tz, ref)
            entry.update(update=True, event_id=target["id"])
            return "updated"

    ev = extract.build_event(post, ocr_text, account, ctx["terms"], cfg)
    if ev is None:
        reason = extract.LAST_SKIP or "not an event"
        entry["skip"] = reason
        ctx.setdefault("skipped", {})[key] = {"handle": post.handle, "url": post.url, "reason": reason,
                                              "text": (post.caption or "").replace("\n", " ")[:110],
                                              "posted_at": post.taken_at.isoformat()}
        return "skipped"
    old = ctx["events"].get(ev["id"])
    if old:                                           # caption was edited: keep history
        ev["updates"], ev["status"] = old["updates"], old["status"]
    ev["image"] = save_poster(post, ev["id"]) or (old or {}).get("image")
    members = (old or {}).get("posts") or []                     # posts already merged into this event
    ev["posts"] = [m for m in members if m["id"] != ev["id"]] + [
        {"id": ev["id"], "url": post.url, "posted_at": post.taken_at.isoformat(), "is_reel": post.is_video, "image": ev["image"]}]
    ctx["events"][ev["id"]] = ev
    entry["event_id"] = ev["id"]
    return "new"


def main(demo=False):
    cfg = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    tz = ZoneInfo(cfg["timezone"])
    now = datetime.now(tz)
    llm_classify.reset_stats()                        # counts LLM calls for this whole run
    accounts = {(p, a["handle"]): a for p, lst in cfg["accounts"].items() for a in (lst or [])}
    avatars = ROOT / "site" / "data" / "avatars"

    ctx = {"cfg": cfg, "tz": tz, "now": now,
           "terms": terms_mod.load(cfg, now.date(), ROOT / "data" / "terms.json", allow_network=not demo)}
    status, state = {}, {"accounts": {}}
    if demo:
        from .demo_posts import make
        ctx["posts"], ctx["events"] = {}, {}
        for post in sorted(make(now), key=lambda p: p.taken_at):
            acct = accounts.get(("instagram", post.handle), {"handle": post.handle, "category": "other"})
            process_post(post, acct, ctx)
    else:
        state = storage.read_json(ROOT / "data" / "state.json", {"accounts": {}})
        ctx["posts"] = storage.read_json(ROOT / "data" / "posts.json", {})
        ctx["events"] = {e["id"]: e for e in storage.read_json(EVENTS_FILE, {}).get("events", [])}

        by_platform = {}
        for (plat, handle), acct in accounts.items():
            skey = f"{plat}:{handle}"
            first = skey not in state["accounts"]
            limit = cfg["posts_first_run"] if first else cfg["posts_per_run"]
            if not first and state["accounts"][skey].get("last_ok"):      # lets the adapter catch up after a failed period
                acct = dict(acct, since=state["accounts"][skey]["last_ok"])
            by_platform.setdefault(plat, []).append((acct, skey, first, limit))

        for plat, jobs in by_platform.items():
            mod = get_source(plat)
            print(f"[{plat}] fetching {len(jobs)} accounts ({sum(j[2] for j in jobs)} of them for the first time)")
            results = {}
            if hasattr(mod, "fetch_many"):            # one request for all accounts (cheaper)
                try:
                    results = mod.fetch_many([(a, lim, first) for a, _, first, lim in jobs])
                except Exception as e:
                    results = {a["handle"]: e for a, *_ in jobs}
            else:                                     # one request per account
                for a, _, first, lim in jobs:
                    try:
                        results[a["handle"]] = mod.fetch(a, lim, first)
                    except Exception as e:            # one broken account must never stop the others
                        results[a["handle"]] = e
                    if not os.environ.get("SKIP_INSTALOADER"):         # nothing was requested, so no pause is needed
                        time.sleep(random.uniform(4, 8))
            if plat == "instagram":                   # fallbacks, in this order: instagrapi (free), then Apify (paid, at most once a week)
                from .sources import apify_instagram, instagrapi_instagram
                results = instagrapi_instagram.rescue(jobs, results)
                apify_instagram.track_failures(jobs, results, state, now)
                results = apify_instagram.rescue(jobs, results, state, now)
                storage.write_json(ROOT / "data" / "state.json", state)     # remember "Apify was used today" even if the run crashes later
            for acct, skey, first, lim in jobs:
                res = results.get(acct["handle"])
                if res is None or isinstance(res, Exception):
                    err = f"{type(res).__name__}: {str(res)[:150]}" if res is not None else "no result returned"
                    status[skey] = {"ok": False, "error": err}
                    print(f"  [{skey}] FAILED: {err}")
                    continue
                info, posts = res
                if info.get("avatar_url"):
                    storage.save_avatar(info["avatar_url"], acct["handle"], avatars)
                outcome = [process_post(p, acct, ctx) for p in sorted(posts, key=lambda p: p.taken_at)]
                partial = bool(info.get("partial"))           # cut short (e.g. Instagram asked us to slow down)
                if not partial:                               # a cut-short first scrape must be repeated next time
                    state["accounts"][skey] = {"first_scraped": state["accounts"].get(skey, {}).get("first_scraped", now.isoformat()),
                                               "last_ok": now.isoformat()}
                    state.get("fail_since", {}).pop(skey, None)
                status[skey] = {"ok": not partial, "posts": len(posts), "new": outcome.count("new"), "updates": outcome.count("updated"),
                                "skipped": outcome.count("skipped")}
                if info.get("note"):
                    status[skey]["note"] = info["note"]
                print(f"  [{skey}] ok: {status[skey]}")

    # club avatars + categories + prune + write
    valid_ids = {c["id"] for c in (cfg.get("categories") or [])}
    removed = 0
    for eid in list(ctx["events"]):                   # entries saved by older runs that are really announcements
        e = ctx["events"][eid]                        # (also saves LLM tokens: they are never classified)
        blob = "\n".join(filter(None, [e.get("title", {}).get("en"), e.get("title", {}).get("fr"),
                                       e.get("description", {}).get("en"), e.get("description", {}).get("fr"),
                                       ctx["posts"].get(eid, {}).get("ocr")]))
        if extract._is_non_event(blob, not e.get("date_only"), bool(e.get("location"))):
            del ctx["events"][eid]
            removed += 1
    if removed:
        print(f"removed {removed} saved entries that are announcements, not events")
    for ev in ctx["events"].values():
        f = avatars / f"{ev['club']['handle']}.jpg"
        ev["club"]["avatar"] = f"data/avatars/{ev['club']['handle']}.jpg" if f.exists() else None
        acct = accounts.get((ev["platform"], ev["club"]["handle"]))
        if acct:                                      # pick up edits made in config.yaml
            ev["club"].update(extract.club_names(acct))
        # Categories: only events that never got an LLM answer (or use a category removed from config.yaml) are classified again.
        # Events labelled by the LLM with the CURRENT prompt keep their labels (change PROMPT_VERSION to relabel everything).
        if (ev.get("category_src") == "llm" and ev.get("category_v") == llm_classify.PROMPT_VERSION
                and ev.get("categories") and all(c in valid_ids for c in ev["categories"])):
            continue
        saved_post = ctx["posts"].get(ev["id"], {})
        text_blob = "\n".join(filter(None, [
            ev.get("title", {}).get("en"),
            ev.get("title", {}).get("fr"),
            ev.get("description", {}).get("en"),
            ev.get("description", {}).get("fr"),
            saved_post.get("ocr"),
        ]))
        title_text = ev.get("title", {}).get("en") or ev.get("title", {}).get("fr") or ""
        cats, src = extract.classify_post(
            text_blob,
            acct or {"category": ev.get("category", "other")},
            cfg,
            title=title_text,
            with_source=True,
        )
        ev["categories"] = cats
        ev["tags"] = cats
        ev["category"] = cats[0]
        ev["category_src"] = src
        ev["category_v"] = llm_classify.PROMPT_VERSION if src == "llm" else None
    stats = llm_classify.get_stats()
    print(f"categories: {stats['llm_calls']} LLM calls, {stats['cache_hits']} from cache, {stats['keyword_fallbacks']} by keywords"
          + (f", models used: {stats['by_model']}" if stats.get("by_model") else "")
          + (f", last problem: {stats['last_error']}" if stats["last_error"] else ""))
    events = storage.prune(merge_events(ctx["events"]), now, cfg, tz)
    overridden = {}
    for eid, ev in events.items():
        fixed = extract.apply_event_overrides(ev, cfg)
        if fixed is not None:
            overridden[fixed["id"]] = fixed
    events = overridden
    payload = storage.public_payload(events, cfg, now)
    if demo:
        storage.write_json(ROOT / "site" / "data" / "events.demo.json", payload)
        print(f"demo: wrote {len(events)} events to site/data/events.demo.json")
        return
    storage.write_json(EVENTS_FILE, payload)
    storage.write_json(ROOT / "site" / "data" / "status.json", {"last_run": now.isoformat(), "accounts": status, "llm": stats})
    old_skips = storage.read_json(ROOT / "data" / "skipped_posts.json", {})      # why posts did NOT become events
    old_skips.update(ctx.get("skipped", {}))
    storage.write_json(ROOT / "data" / "skipped_posts.json",
                       dict(sorted(old_skips.items(), key=lambda kv: kv[1].get("posted_at", ""), reverse=True)[:200]))
    storage.write_json(ROOT / "data" / "state.json", state)
    keep_after = now.date().toordinal() - 120
    ctx["posts"] = {k: v for k, v in ctx["posts"].items() if datetime.fromisoformat(v["seen"]).toordinal() >= keep_after}
    storage.write_json(ROOT / "data" / "posts.json", ctx["posts"])
    used = {e.get("image") for e in events.values()}
    for f in POSTERS.glob("*.jpg"):                   # delete pictures of events that no longer exist
        if f"data/posters/{f.name}" not in used:
            f.unlink()
    print(f"done: {len(events)} events saved")


if __name__ == "__main__":
    main(demo="--demo" in sys.argv)
