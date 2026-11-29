"""Hybrid multi-label event categorizer (normalized phrases/tokens + TF-IDF fallback)."""
import math
import re
import unicodedata

CATEGORY_SPECS = {
    "study": {"en": "Study Groups", "fr": "Groupes d'étude", "kw": ["study group", "study session", "study night", "study sesh", "exam prep", "midterm review", "final review", "mock exam", "tutoring", "dgd", "groupe d'etude", "seance d'etude", "revision", "examen blanc", "tutorat", "mi-session"]},
    "academic": {"en": "Academic", "fr": "Études", "kw": ["lecture", "panel", "symposium", "colloquium", "speaker", "guest speaker", "seminar", "debate", "research", "journal club", "bioethics", "thesis", "conference", "table ronde", "colloque", "seminaire", "debat", "recherche", "conferencier"]},
    "workshops": {"en": "Workshops", "fr": "Ateliers", "kw": ["workshop", "bootcamp", "hands-on", "tutorial", "training", "how to", "certification", "first aid", "coding", "intro to", "masterclass", "atelier", "formation", "initiation", "apprentissage", "premiers soins", "cours intensif"]},
    "career": {"en": "Career", "fr": "Carrière", "kw": ["career", "resume", "cv", "linkedin", "co-op", "coop", "internship", "recruiter", "info session", "job fair", "interview", "carriere", "entrevue", "stage d'ete", "stage remunere", "recrutement", "seance d'information", "salon de l'emploi"]},
    "networking": {"en": "Networking", "fr": "Réseautage", "kw": ["networking", "mixer", "coffee chat", "alumni", "industry night", "meet and greet", "reseautage", "anciens", "rencontre professionnelle", "5 a 7"]},
    "social": {"en": "Social", "fr": "Social", "kw": ["social", "party", "pub night", "trivia", "karaoke", "formal", "gala", "hangout", "icebreaker", "101 week", "frosh", "boat cruise", "banquet", "soiree", "fete", "jeu-questionnaire", "bal", "semaine 101", "brise-glace"]},
    "cultural": {"en": "Cultural", "fr": "Culturel", "kw": ["cultural", "heritage", "diaspora", "tradition", "international", "language exchange", "francophonie", "black history", "asian heritage", "indigenous", "eid", "diwali", "lunar new year", "culturel", "patrimoine", "echange linguistique", "interculturel", "autochtone", "histoire des noirs"]},
    "arts": {"en": "Arts", "fr": "Arts", "kw": ["art", "painting", "paint night", "craft", "pottery", "origami", "photography", "film", "movie night", "screening", "open mic", "poetry", "book club", "reading", "concert", "theatre", "peinture", "artisanat", "cinema", "soiree film", "micro ouvert", "poesie", "club de lecture", "spectacle"]},
    "sports": {"en": "Sports", "fr": "Sports", "kw": ["sports", "intramural", "tournament", "match", "basketball", "soccer", "volleyball", "hockey", "badminton", "tennis", "swimming", "gym", "workout", "fitness", "dodgeball", "varsity", "gee-gees", "run club", "running", "yoga", "pilates", "climbing", "bouldering", "skate", "skating", "rideau canal", "tournoi", "course a pied", "5k", "10k", "marathon", "entrainement", "patinage", "escalade", "conditionnement"]},
    "gaming": {"en": "Gaming", "fr": "Jeux", "kw": ["gaming", "esports", "lan", "valorant", "league of legends", "smash", "mario kart", "board game", "tabletop", "d&d", "dnd", "chess", "game night", "board games", "card games", "video games", "uno", "jackbox", "jeux video", "sport electronique", "jeux de societe", "echecs", "tournoi lan"]},
    "outdoors": {"en": "Outdoors", "fr": "Plein air", "kw": ["outdoors", "hike", "hiking", "gatineau park", "camping", "ski", "snowboard", "snowshoe", "kayak", "canoe", "apple picking", "day trip", "excursion", "nature", "plein air", "randonnee", "parc de la gatineau", "raquette", "autocueillette", "sortie"]},
    "wellness": {"en": "Wellness", "fr": "Bien-être", "kw": ["wellness", "mental health", "mindfulness", "meditation", "de-stress", "therapy dog", "self-care", "burnout", "support group", "sexual health", "harm reduction", "bien-etre", "sante mentale", "pleine conscience", "meditation", "anti-stress", "zootherapie"]},
    "sustainability": {"en": "Sustainability", "fr": "Développement durable", "kw": ["sustainability", "sustainable", "eco", "climate", "environment", "recycling", "thrift", "clothing swap", "repair cafe", "zero waste", "garden", "cleanup", "developpement durable", "ecologie", "climat", "environnement", "friperie", "echange de vetements", "zero dechet"]},
    "volunteering": {"en": "Volunteering", "fr": "Bénévolat", "kw": ["volunteer", "volunteering", "food drive", "blood drive", "community service", "outreach", "benevolat", "benevole", "collecte de denrees", "collecte de sang", "entraide"]},
    "fundraising": {"en": "Fundraising", "fr": "Collecte de fonds", "kw": ["fundraiser", "fundraising", "charity", "bake sale", "donation", "proceeds", "raffle", "collecte de fonds", "charite", "vente de patisseries", "dons", "tirage caritatif"]},
    "activism": {"en": "Activism", "fr": "Activisme", "kw": ["activism", "protest", "rally", "advocacy", "petition", "women's march", "protest march", "marche pour", "marche contre", "solidarity", "strike", "activisme", "manifestation", "rassemblement", "plaidoyer", "petition", "solidarite", "greve"]},
    "competitions": {"en": "Competitions", "fr": "Compétitions", "kw": ["hackathon", "case comp", "case competition", "pitch", "datathon", "designathon", "capture the flag", "ctf", "robotics", "compete", "prize pool", "competition", "etude de cas", "concours", "prix a gagner"]},
    "food": {"en": "Food", "fr": "Nourriture", "kw": ["food", "pizza", "pancake", "breakfast", "lunch", "dinner", "bbq", "potluck", "snacks", "refreshments", "coffee", "tea", "boba", "catering", "cooking", "baking", "sweet treats", "halal", "vegan", "nourriture", "repas", "dejeuner", "diner", "souper", "collations", "rafraichissements", "cafe"]},
    "freebies": {"en": "Freebies", "fr": "Gratuités", "kw": ["freebie", "freebies", "giveaway", "giveaways", "merch", "swag", "free store", "free stuff", "free clothes", "free books", "free merch", "household items", "objets gratuits", "magasin gratuit", "vetements gratuits", "cadeaux", "tirage"]},
    "spiritual": {"en": "Spiritual", "fr": "Spirituel", "kw": ["spiritual", "faith", "prayer", "jumuah", "jummah", "bible study", "worship", "interfaith", "halaqa", "shabbat", "fellowship", "chaplaincy", "spirituel", "foi", "priere", "etude biblique", "interreligieux", "aumonerie"]},
    "campus": {"en": "Campus", "fr": "Campus", "kw": ["general assembly", "ag", "town hall", "election", "referendum", "uosu", "seuo", "board of directors", "club fair", "orientation", "open house", "exec", "hiring", "assemblee generale", "elections", "referendum", "foire aux clubs", "portes ouvertes", "recrutement"]},
    "other": {"en": "Other", "fr": "Autre", "kw": []},
}

LEGACY_MAP = {"religion": "spiritual", "academic": "academic", "culture": "cultural"}
SHORT_TOKENS = {"ag", "cv", "lan", "eco", "d&d", "dnd", "ctf", "5 a 7"}


def norm_text(s):
    s = unicodedata.normalize("NFKD", (s or "").lower())
    s = "".join(ch for ch in s if not unicodedata.combining(ch))
    s = re.sub(r"['’]", "'", s)
    return re.sub(r"\s+", " ", s).strip()


def _compile_kw(kw):
    nk = norm_text(kw)
    if not nk:
        return None
    esc = re.escape(nk)
    if nk in SHORT_TOKENS or len(nk) <= 3:
        return re.compile(rf"(?<![a-z0-9]){esc}(?![a-z0-9])")
    return re.compile(rf"\b{esc}\b")


COMPILED = {
    cid: [(kw, _compile_kw(kw), 1.5 if len(norm_text(kw)) >= 6 else 1.0) for kw in spec["kw"]]
    for cid, spec in CATEGORY_SPECS.items()
}


def _tokens(s):
    return re.findall(r"[a-z0-9]{2,}", norm_text(s))


def _tfidf_scores(text, valid_ids):
    """Lightweight pure-Python cosine similarity against category keyword profiles."""
    docs = {cid: _tokens(" ".join([CATEGORY_SPECS[cid]["en"], CATEGORY_SPECS[cid]["fr"], *CATEGORY_SPECS[cid]["kw"]])) for cid in valid_ids}
    q_toks = _tokens(text)
    if not q_toks:
        return {}
    n_docs = len(docs) + 1
    df = {}
    for toks in [*docs.values(), q_toks]:
        for w in set(toks):
            df[w] = df.get(w, 0) + 1

    def vec(toks):
        tf = {}
        for w in toks:
            tf[w] = tf.get(w, 0) + 1
        out = {w: (1 + math.log(c)) * math.log((1 + n_docs) / (1 + df.get(w, 0))) for w, c in tf.items()}
        norm = math.sqrt(sum(v * v for v in out.values())) or 1.0
        return {w: v / norm for w, v in out.items()}

    qv = vec(q_toks)
    scores = {}
    for cid, toks in docs.items():
        dv = vec(toks)
        scores[cid] = sum(v * dv.get(w, 0.0) for w, v in qv.items())
    return scores


def classify_event(title, body, account_default="other", allowed_ids=None, max_tags=3):
    valid = [cid for cid in CATEGORY_SPECS if cid != "other" and (not allowed_ids or cid in allowed_ids)]
    n_title, n_body = norm_text(title), norm_text(body)
    scores = {}
    for cid in valid:
        s = 0.0
        for _kw, rx, weight in COMPILED.get(cid, ()):
            if not rx:
                continue
            s += len(rx.findall(n_title)) * weight * 1.6
            s += len(rx.findall(n_body)) * weight
        if s > 0:
            scores[cid] = s

    if not scores:
        sim = _tfidf_scores(f"{title} {body}", valid)
        best = [cid for cid, sc in sorted(sim.items(), key=lambda kv: -kv[1]) if sc >= 0.14][:2]
        if best:
            return best
        fb = LEGACY_MAP.get(account_default or "other", account_default or "other")
        if allowed_ids and fb not in allowed_ids and fb != "other":
            fb = "other"
        return [fb]

    order = {cid: i for i, cid in enumerate(CATEGORY_SPECS)}
    ranked = [cid for cid, _ in sorted(scores.items(), key=lambda kv: (-kv[1], order[kv[0]]))]
    top = scores[ranked[0]]
    return [cid for cid in ranked if scores[cid] >= 0.4 * top][:max_tags]
