"""Turn ONE post (caption + OCR text merged) into an event dict, or None if not an event."""
import re
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from . import categorize, dates, details, llm_classify
from . import terms as terms_mod
from .translate import translate

# Posts that are announcements, not events: recaps, reports, service notices, surveys, course evaluations.
# Checked on the normalised text (lowercase, no accents), BEFORE anything is sent to the LLM, and again on saved events.
NON_EVENT_RE = re.compile(r"\b(?:" + "|".join([
    # recaps and reports
    r"recap", r"throwback", r"that'?s a wrap", r"highlight reel", r"year in review", r"retrospective", r"bilan",
    r"(?:impact|annual|year[- ]end|activity) report", r"rapport (?:d'impact|annuel|d'activites)",
    r"thank(?:s| you) (?:so much )?(?:for coming|to everyone who|to all who)", r"merci d'etre (?:venus|venues|venu)",
    r"winners? (?:are|is|announced)", r"results are (?:in|out)", r"resultats (?:sont|du)",
    # service notices: last day, closed until, new hours
    r"last day to (?:shop|visit|pick ?up|drop ?off|donate|use)", r"derniere (?:journee|chance) pour",
    r"clos(?:e|es|ed|ing) until", r"closed for (?:the )?(?:holidays?|winter|break|semester|summer|reading week|exams?)",
    r"will re-?open", r"re-?open(?:s|ing)? (?:in|on)", r"new (?:opening )?hours", r"holiday hours",
    r"ferm(?:e|ee|es|ees) (?:jusqu|pour)", r"rouvrira", r"reouvr",
    # platform / admin reminders
    r"course evaluations?", r"student evaluations?", r"evaluate your courses", r"evaluations? de cours", r"evaluez vos cours",
    r"survey", r"sondage", r"questionnaire",
]) + r")\b")

LEGACY_CATEGORY_MAP = {
    "religion": "spiritual",
    "culture": "cultural",
}

CATEGORY_KEYWORDS = {
    "academic": re.compile(
        r"\b(?:study|exam|midterm|finals?|lecture|seminar|research|lab|thesis|tutoring|info session|symposium|colloquium|academic|panel discussion|guest lecture|étude|etude|examen|recherche|séminaire|seminaire|académique|academique)\b",
        re.I,
    ),
    "workshops": re.compile(
        r"\b(?:workshop|workshops|bootcamp|hands-on|training|masterclass|skill-building|how to|tutorial|atelier|ateliers|formation|initiation)\b",
        re.I,
    ),
    "networking": re.compile(
        r"\b(?:networking|network|career|industry|alumni|recruiter|linkedin|resume|cv|mixer|fireside|coffee chat|employer|internship|co-op|réseautage|carriere|carrière|employeur|stage)\b",
        re.I,
    ),
    "social": re.compile(
        r"\b(?:social|hangout|pub night|icebreaker|speed friending|meet and greet|meet & greet|party|gala|formal|semi-formal|trivia|karaoke|soiree|soirée|rencontre|amical|fête|fete)\b",
        re.I,
    ),
    "cultural": re.compile(
        r"\b(?:cultural|culture|heritage|festival|language exchange|tradition|eid|lunar new year|diwali|francophonie|multicultural|culturel|culturelle|patrimoine|échange linguistique)\b",
        re.I,
    ),
    "arts": re.compile(
        r"\b(?:art|arts|painting|paint|drawing|sketch|pottery|craft|crafts|photography|film|movie|cinema|poetry|open mic|music|concert|band|choir|theatre|theater|dance|improv|exhibition|gallery|peinture|dessin|poterie|artisanat|cinéma|poésie|musique|théâtre|danse|exposition)\b",
        re.I,
    ),
    "sports": re.compile(
        r"\b(?:intramural|sport|sports|match|game|try ?out|workout|run|running|fitness|basketball|soccer|volleyball|badminton|tennis|hockey|swim|skating|martial arts|yoga|climbing|bouldering|entrainement|entraînement|patinage|escalade)\b",
        re.I,
    ),
    "gaming": re.compile(
        r"\b(?:gaming|esports|e-sports|video game|board game|board games|game night|tabletop|d&d|dungeons|smash|valorant|league of legends|mario kart|minecraft|chess|lan party|jeux vidéo|jeux de société|échecs)\b",
        re.I,
    ),
    "outdoors": re.compile(
        r"\b(?:outdoor|outdoors|hike|hiking|trail|camping|camp|canoe|kayak|ski|skiing|snowshoe|nature|park|gatineau|arboretum|picnic|stargazing|plein air|randonnée|randonnee|canot|pique-nique)\b",
        re.I,
    ),
    "wellness": re.compile(
        r"\b(?:wellness|well-being|wellbeing|mental health|mindfulness|meditation|self-care|stress|therapy dog|support group|nutrition|health|santé mentale|bien-être|bien etre|méditation|gestion du stress)\b",
        re.I,
    ),
    "volunteering": re.compile(
        r"\b(?:volunteer|volunteering|community service|cleanup|clean-up|food bank|shelter|giving back|outreach|bénévolat|benevolat|bénévole|nettoyage|entraide|communautaire)\b",
        re.I,
    ),
    "fundraising": re.compile(
        r"\b(?:fundraiser|fundraising|charity|donate|donation|bake sale|raffle|proceeds|benefit|sponsorship|collecte de fonds|charité|don|dons|vente de pâtisseries|tirage)\b",
        re.I,
    ),
    "activism": re.compile(
        r"\b(?:activism|advocacy|protest|rally|march|awareness|solidarity|justice|climate|sustainability|human rights|petition|town hall|activisme|mobilisation|manifestation|sensibilisation|solidarité|droits|climat)\b",
        re.I,
    ),
    "competitions": re.compile(
        r"\b(?:competition|competitions|tournament|hackathon|case comp|case competition|pitch|debate|mun|model un|olympiad|contest|championship|concours|compétition|tournoi|débat)\b",
        re.I,
    ),
    "food": re.compile(
        r"\b(?:pizza|coffee|café|cafe|brunch|breakfast|lunch|dinner|snack|snacks|food|boba|tea|pancake|bbq|potluck|free food|refreshments|nourriture|repas|goûter|gouter|rafraîchissements)\b",
        re.I,
    ),
    "spiritual": re.compile(
        r"\b(?:spiritual|prayer|jummah|iftar|halaqa|bible study|chapel|faith|mosque|church|interfaith|worship|devotional|spirituel|spirituelle|prière|priere|foi|interreligieux)\b",
        re.I,
    ),
}


def club_names(account):
    """name_en/name_fr and acronym_en/acronym_fr from config.yaml. A plain name/acronym works for both
    languages, and if only one language is filled in it is used for the other."""
    def pick(key):
        en = account.get(f"{key}_en") or account.get(key) or ""
        fr = account.get(f"{key}_fr") or account.get(key) or ""
        return {"en": en or fr, "fr": fr or en}
    return {"name": pick("name"), "acronym": pick("acronym")}


def classify_post(text, account, cfg, title="", with_source=False):
    """Return ordered list of matching category IDs for a post (up to 4), falling back to account default."""
    valid_list = [c["id"] for c in (cfg.get("categories") or []) if c.get("id")]
    valid = set(valid_list)
    raw_default = (account or {}).get("category") or "other"
    default_cat = LEGACY_CATEGORY_MAP.get(raw_default, raw_default)
    if valid and default_cat not in valid:
        default_cat = "other" if "other" in valid else next(iter(valid))

    allowed = [cid for cid in categorize.CATEGORY_SPECS if not valid or cid in valid]
    if "other" not in allowed and (not valid or "other" in valid):
        allowed.append("other")

    club = (account or {}).get("name_en") or (account or {}).get("handle") or ""
    tags, source = llm_classify.classify(          # source is "llm" or "keywords" (the fallback)
        title=title,
        body=text or "",
        account_default=default_cat,
        allowed_ids=allowed,
        club=club,
    )
    cleaned = [LEGACY_CATEGORY_MAP.get(c, c) for c in (tags or [])]
    cleaned = [c for c in dict.fromkeys(cleaned) if not valid or c in valid][:3]

    if default_cat == "spiritual" and (not valid or "spiritual" in valid):
        cleaned = ["spiritual"] + [c for c in cleaned if c != "spiritual"]
        cleaned = cleaned[:3]

    result = cleaned or [default_cat]
    return (result, source) if with_source else result


def apply_event_overrides(ev, cfg):
    """Apply manual overrides from config.yaml keyed by event id or post_url."""
    overrides = cfg.get("overrides") or {}
    if not isinstance(overrides, dict) or not ev:
        return ev

    ov = overrides.get(ev.get("id")) or overrides.get(ev.get("post_url"))
    if not isinstance(ov, dict):
        return ev

    if ov.get("hidden") is True:
        return None

    for key in ("title", "description", "location", "start", "end", "end_date", "cost", "status", "image"):
        if key in ov and ov[key] is not None:
            if key in ("title", "description") and isinstance(ov[key], str):
                ev[key] = {"en": ov[key], "fr": ov[key]}
            else:
                ev[key] = ov[key]

    if "categories" in ov and isinstance(ov["categories"], list) and ov["categories"]:
        cats = [LEGACY_CATEGORY_MAP.get(c, c) for c in ov["categories"] if isinstance(c, str)]
        cats = list(dict.fromkeys(cats))[:4]
        if cats:
            ev["categories"] = cats
            ev["tags"] = cats
            ev["category"] = cats[0]

    return ev


LAST_SKIP = None      # why the last post did not become an event (run.py writes it to data/skipped_posts.json)


def _skip(reason):
    global LAST_SKIP
    LAST_SKIP = reason


# "Informational" posts that are never events: video series, episodes, a new video / podcast / newsletter / infographic ...
# They are dropped even when they contain a date, unless the post ALSO shows real event cues (screening, RSVP, in person ...).
STRONG_NON_EVENT_RE = re.compile(r"\b(?:" + "|".join([
    r"(?:informational|information|informative|educational|awareness|explainer|video|youtube) (?:video )?series",
    r"serie (?:de )?videos?", r"serie (?:d')?(?:information|informative|educative)",
    r"episode\s*#?\d+", r"(?:new|latest|next|nouvel|nouvelle) (?:episode|video|vlog|podcast|reel|article|blog ?post|newsletter|infographic|issue|numero)",
    r"nouvel episode", r"nouvelle video", r"podcast", r"infographic\w*", r"newsletter", r"infolettre", r"blog ?post",
    r"now (?:live|available|streaming)", r"watch (?:it |now |here )?on (?:youtube|our)", r"link in (?:our )?bio to (?:watch|read|listen)",
]) + r")\b")
EVENT_CUE_RE = re.compile(r"\b(?:screening|projection|viewing party|watch party|join us (?:in person|at)|in[- ]person|rsvp|register|registration|"
                          r"inscri\w+|doors|tickets?|billets?|recording|enregistrement|panel|workshop|atelier|salle|room \w*\d|local \w*\d)\b")


SERIES_RE = re.compile(r"\b(?:series|serie|serial)\b")
WEEKLY_RE = re.compile(r"\b(?:each|every|chaque) (?:week|semaine)\b|\bweekly\b|\bhebdo\w*")


def _non_event_match(text, has_time, has_location):
    """Returns the reason (a short text) if the post is an announcement, else None."""
    n = dates.norm(text or "")
    m = STRONG_NON_EVENT_RE.search(n)
    if m and not EVENT_CUE_RE.search(n):
        return f"announcement: '{m.group(0)}' (video series / informational post)"
    if (SERIES_RE.search(n) and WEEKLY_RE.search(n) and not has_time and not has_location
            and not EVENT_CUE_RE.search(n)):           # "our weekly ... series" teaser, no time, no place
        return "announcement: a weekly series described without a time or place"
    m = NON_EVENT_RE.search(n)
    if m and not (has_time and has_location):
        return f"announcement: '{m.group(0)}' without a specific time and place"
    return None


def _is_non_event(text, has_time, has_location):
    """True for announcements. (A real event stays when it shows event cues, or a specific time AND a place.)"""
    return _non_event_match(text, has_time, has_location) is not None


def build_event(post, ocr_text, account, terms, cfg):
    _skip("hidden by an override in config.yaml, or not an event")
    tz = ZoneInfo(cfg["timezone"])
    caption = post.caption or ""
    raw = (caption + "\n" + (ocr_text or "")).strip()   # merge caption + image text
    t = dates.norm(raw)
    lang = details.language_info(t, raw)
    ref = post.taken_at.astimezone(tz).date()
    hits = dates.find_dates(t, ref, dmy=(lang["text_lang"] == "fr"))
    ev_hits = [h for h in hits if h.kind == "event"]
    dl_hits = [h for h in hits if h.kind == "deadline"]
    until_hits = [h for h in hits if h.kind == "until"]
    main = ev_hits[0] if ev_hits else (dl_hits[0] if dl_hits else None)
    if main is None:
        _skip("no date found in the caption or the poster text")
        return None

    start_t, end_t = dates.find_times(t)
    location = details.find_location(raw)
    why = _non_event_match(raw, start_t is not None, bool(location))
    if why:
        _skip(why)
        return None

    start_date, end_date = main.start, main.end
    combine = lambda d, tm: datetime.combine(d, tm, tzinfo=tz)

    # ---- recurrence (only if the post says so)
    recurrence = None
    rec = details.find_recurrence(t)
    if rec:
        wd = rec["weekday"] if rec["weekday"] is not None else start_date.weekday()
        start_date = start_date + timedelta(days=(wd - start_date.weekday()) % 7)
        end_date = None
        until = until_hits[0].start if until_hits else terms_mod.assumed_end(terms, start_date)
        occ, d = [], start_date
        while d <= until and len(occ) < 80:
            occ.append(combine(d, start_t or time(0)).isoformat())
            d += timedelta(days=rec["step"])
        recurrence = {
            "freq": "weekly" if rec["step"] == 7 else "biweekly",
            "until": until.isoformat(),
            "until_assumed": not until_hits,
            "occurrences": occ or [combine(start_date, start_t or time(0)).isoformat()],
        }

    start = combine(start_date, start_t or time(0))
    end = None
    if end_t:
        end = combine(end_date or start_date, end_t)
        if end <= start:
            end += timedelta(days=1)
    elif end_date:
        end = combine(end_date, time(23, 59))
    duration = int((end - start).total_seconds() // 60) if (end and start_t) else None

    # ---- dependency (sign-up deadline or numbered series)
    dep = {}
    if dl_hits:
        dep["deadline"] = dl_hits[0].start.isoformat()
    ser = details.find_series(t)
    title = details.guess_title(caption, ocr_text)
    if ser:
        key = re.sub(
            r"\s+",
            " ",
            re.sub(
                r"[\d#]+|\b(?:workshop|session|part|week|atelier|seance|partie|of|de)\b",
                "",
                dates.norm(title),
            ),
        ).strip()
        dep.update({"series_key": f"{post.handle}:{key}", "index": ser["index"], "total": ser["total"]})

    # ---- title / description in both languages
    caption_d = details.strip_info_lines(caption, bool(location), start_t is not None)
    desc = details.clean_description(caption_d, ocr_text)
    title_en = title_fr = title
    desc_en = desc_fr = desc
    translated_from = None
    split = details.split_bilingual_title(title)          # "Resume Workshop | Atelier de CV"
    bi = details.split_bilingual(caption_d) if lang["langs"] == ["en", "fr"] else None
    if bi:
        title_en, title_fr = bi["title_en"] or title, bi["title_fr"] or title
        desc_en = details.clean_description(bi["en"], "")
        desc_fr = details.clean_description(bi["fr"], "")
    if split:
        title_en, title_fr = split
    elif bi:
        pass
    elif lang["note"] in ("only_en", "only_fr"):
        src = "en" if lang["note"] == "only_en" else "fr"
        dst = "fr" if src == "en" else "en"
        tt, dd = translate(title, src, dst), translate(desc, src, dst)
        if tt or dd:
            translated_from = src
            if src == "en":
                title_fr, desc_fr = tt or title, dd or desc
            else:
                title_en, desc_en = tt or title, dd or desc

    categories, category_src = classify_post(raw, account, cfg, title=title, with_source=True)

    event = {
        "id": f"{post.platform}:{post.post_id}",
        "platform": post.platform, "post_id": post.post_id, "post_url": post.url,
        "posted_at": post.taken_at.isoformat(),
        "club": {"handle": account["handle"], **club_names(account), "avatar": None},
        "category": categories[0], "categories": categories, "tags": categories, "category_src": category_src,
        "category_v": llm_classify.PROMPT_VERSION if category_src == "llm" else None,
        "title": {"en": title_en, "fr": title_fr},
        "description": {"en": desc_en, "fr": desc_fr},
        "start": start.isoformat(), "end": end.isoformat() if end else None,
        "end_date": end_date.isoformat() if end_date else None,
        "date_only": start_t is None, "duration_min": duration,
        "location": location,
        "rsvp_required": details.find_rsvp(t),
        "cost": details.find_cost(t),
        "languages": lang["langs"], "language_note": lang["note"], "translated_from": translated_from,
        "recurrence": recurrence, "dependency": dep or None,
        "updates": [], "status": "active", "image": None, "is_reel": post.is_video, "posts": [],
    }
    return apply_event_overrides(event, cfg)
