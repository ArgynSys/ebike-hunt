"""SQLite-backed query evolution and a yield-weighted UCB1 scheduler."""
from __future__ import annotations

import math
import re
from datetime import datetime, timedelta, timezone

import db
from config import TARGET_CITY

SOURCES = ("avito", "wb", "ozon", "ali")
SEED_TERMS = {
    "ready_72v": ("аккумулятор 72в", "акб 72v", "батарея 20s", "аккумулятор 84v"),
    "diy_cells": ("ячейки lifepo4", "призмы catl", "призмы eve", "ячейки 21700", "ячейки 20s"),
    "donor": ("акб 60v 50ah", "акб 60v 60ah", "неисправный аккумулятор", "акб на разбор"),
}
STOPWORDS = {
    "аккумулятор", "акб", "батарея", "для", "после", "новый", "новая", "купить", "продам",
    "продажа", "отличный", "хороший", "состоянии", "состояние", "руб", "рублей", "цена",
    "зарядка", "есть", "без", "комплект", "город", "только", "самовывоз", "доставка",
}
STABLE_TERMS = {
    "лифер", "призмы", "пакеты", "сборка", "разбор", "перепаковка", "catl", "eve", "lishen",
    "samsung", "lg", "21700", "18650", "jbd", "jk", "bms", "surron", "wenbox", "citycoco",
    "72в", "72v", "84в", "84v", "20s",
}


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _city_slug(value: str) -> str:
    table = str.maketrans({"а":"a","б":"b","в":"v","г":"g","д":"d","е":"e","ё":"e",
        "ж":"zh","з":"z","и":"i","й":"y","к":"k","л":"l","м":"m","н":"n","о":"o",
        "п":"p","р":"r","с":"s","т":"t","у":"u","ф":"f","х":"kh","ц":"ts","ч":"ch",
        "ш":"sh","щ":"shch","ъ":"","ы":"y","ь":"","э":"e","ю":"yu","я":"ya"})
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", value.lower().translate(table))).strip("-")


def seed_queries() -> int:
    """Insert the small, portable initial query set. Safe to run on each boot."""
    seeds = []
    for source in SOURCES:
        for category, terms in SEED_TERMS.items():
            for term in terms:
                seeds.append((source, term, "country", "newest", category, "seed"))
        if source == "avito":
            for category, terms in SEED_TERMS.items():
                for term in terms[:2]:
                    seeds.append((source, term, TARGET_CITY, "local", category, "seed"))
            for term in SEED_TERMS["donor"]:
                seeds.append((source, term, "country", "donor", "donor", "seed"))
            for category, terms in SEED_TERMS.items():
                for term in terms[:2]:
                    seeds.append((source, term, "country", "private", category, "seed"))
    with db.connect() as conn:
        before = conn.total_changes
        conn.executemany(
            """INSERT OR IGNORE INTO queries(source,query_text,region,sort_mode,category,origin)
               VALUES(?,?,?,?,?,?)""", seeds)
        return conn.total_changes - before


def ucb1_score(query, total_pulls: int | None = None, exploration: float = 1.4) -> float:
    """Yield reward plus UCB exploration; untested hypotheses rank first."""
    pulls = int(query["pulls"] or 0)
    if pulls <= 0:
        return float("inf")
    if total_pulls is None:
        with db.connect() as conn:
            total_pulls = conn.execute("SELECT COALESCE(SUM(pulls),0) FROM queries WHERE archived_at IS NULL").fetchone()[0]
    valid = float(query["valid_found"] or 0)
    imba = float(query["imba_found"] or 0)
    private = float(query["private_found"] or 0)
    best = query["best_rub_per_100wh"]
    price_yield = max(0.0, 1.0 - float(best) / 1800.0) if best is not None else 0.0
    mean_yield = (valid + 2.5 * imba + 1.5 * private + price_yield) / pulls
    return mean_yield + exploration * math.sqrt(2.0 * math.log(max(2, int(total_pulls))) / pulls)


def select_queries(source: str, limit: int = 3) -> list[dict]:
    """Return the best currently eligible queries for one marketplace."""
    seed_queries()
    with db.connect() as conn:
        total_pulls = conn.execute("SELECT COALESCE(SUM(pulls),0) FROM queries WHERE archived_at IS NULL").fetchone()[0]
        rows = [dict(row) for row in conn.execute(
            """SELECT * FROM queries WHERE source=? AND archived_at IS NULL
               AND (cooldown_until IS NULL OR cooldown_until <= ?)
               ORDER BY id""", (source, now_utc().isoformat(timespec="seconds")))
        ]
    rows.sort(key=lambda q: (ucb1_score(q, total_pulls), -q["id"]), reverse=True)
    return rows[:max(0, limit)]


def extract_terms(text: str) -> list[str]:
    """Extract repeatable domain tokens and useful adjacent bigrams."""
    normalized = text.casefold().replace("ё", "е")
    tokens = re.findall(r"[a-zа-я0-9]+(?:[.-][a-zа-я0-9]+)?", normalized)
    useful = []
    for token in tokens:
        if token in STOPWORDS or len(token) < 3 or token.isdigit() and len(token) < 4:
            continue
        if token in STABLE_TERMS or re.search(r"\d", token) or len(token) >= 5:
            useful.append(token)
    result = list(dict.fromkeys(useful))
    for left, right in zip(tokens, tokens[1:]):
        phrase = f"{left} {right}"
        if (left in STABLE_TERMS or re.search(r"\d", left)) and right not in STOPWORDS and len(right) >= 3:
            result.append(phrase)
    return result[:40]


def _hypothesis(category: str, term: str) -> str:
    if category == "diy_cells":
        return f"ячейки {term} 20s"
    if category == "donor":
        return f"донор аккумулятора {term}"
    return f"аккумулятор 72в {term}"


def mine_listing(source: str, region: str, category: str, listing: dict) -> int:
    """Mine a fully fetched card independently of its original search pull."""
    if listing.get("seller_type") != "private" and float(listing.get("rub_per_100wh") or 99999) > 1300:
        return 0
    text = " ".join(str(listing.get(k) or "") for k in ("title", "snippet", "description"))
    candidates = {_hypothesis(category, term) for term in extract_terms(text)}
    if not candidates:
        return 0
    with db.connect() as conn:
        before = conn.total_changes
        conn.executemany("""INSERT OR IGNORE INTO queries(source,query_text,region,sort_mode,category,origin)
                           VALUES(?,?,?,?,?,'mined')""",
                         [(source, query, region, "newest", category) for query in candidates if len(query) <= 80])
        return conn.total_changes - before


def record_query_result(query_id: int, listings: list[dict], valid: list[dict], *, now: datetime | None = None) -> None:
    """Record one pull, cool down empty keys, archive five consecutive misses, and mine good lots."""
    now = now or now_utc()
    stamp = now.astimezone(timezone.utc).isoformat(timespec="seconds")
    valid_count = len(valid)
    imba_count = sum(bool(x.get("is_imba")) for x in valid)
    private_count = sum(x.get("seller_type") == "private" for x in valid)
    costs = [float(x["rub_per_100wh"]) for x in valid if x.get("rub_per_100wh") is not None]
    best = min(costs) if costs else None
    source = region = category = None
    with db.connect() as conn:
        row = conn.execute("SELECT source,region,category FROM queries WHERE id=?", (query_id,)).fetchone()
        if not row:
            return
        source, region, category = row["source"], row["region"], row["category"]
        conn.execute("""INSERT INTO query_runs(query_id,run_at,found_count,valid_found,imba_found,
                       private_found,best_rub_per_100wh) VALUES(?,?,?,?,?,?,?)""",
                     (query_id, stamp, len(listings), valid_count, imba_count, private_count, best))
        conn.execute("""UPDATE queries SET pulls=pulls+1,valid_found=valid_found+?,imba_found=imba_found+?,
                       private_found=private_found+?,best_rub_per_100wh=CASE
                       WHEN ? IS NULL THEN best_rub_per_100wh
                       WHEN best_rub_per_100wh IS NULL OR ? < best_rub_per_100wh THEN ?
                       ELSE best_rub_per_100wh END,last_run_at=?,
                       zero_streak=CASE WHEN ?=0 THEN zero_streak+1 ELSE 0 END,
                       cooldown_until=?,archived_at=CASE WHEN ?=0 AND zero_streak+1>=5 THEN ?
                       WHEN ?>0 THEN NULL ELSE archived_at END WHERE id=?""",
                     (valid_count, imba_count, private_count, best, best, best, stamp,
                      valid_count, (now + timedelta(minutes=15)).astimezone(timezone.utc).isoformat(timespec="seconds"),
                      valid_count, stamp, valid_count, query_id))
        if valid_count:
            conn.execute("UPDATE queries SET zero_streak=0,archived_at=NULL WHERE id=?", (query_id,))
        good_lots = [x for x in valid if x.get("seller_type") == "private" or
                     (x.get("rub_per_100wh") is not None and x["rub_per_100wh"] <= 1300)]
        candidates: set[tuple[str, str]] = set()
        for lot in good_lots:
            text = " ".join(str(lot.get(k) or "") for k in ("title", "snippet", "description"))
            item_category = lot.get("category", category)
            for term in extract_terms(text):
                candidates.add((item_category, _hypothesis(item_category, term)))
        for mined_category, text in candidates:
            if len(text) > 80:
                continue
            conn.execute("""INSERT OR IGNORE INTO queries(source,query_text,region,sort_mode,category,origin)
                           VALUES(?,?,?,?,?,'mined')""",
                         (source, text, region, "newest", mined_category))
        # Bound the active hypothesis pool while retaining top-yield and untested keys.
        conn.execute("""UPDATE queries SET archived_at=? WHERE source=? AND archived_at IS NULL
                       AND origin='mined' AND id NOT IN (SELECT id FROM queries WHERE source=?
                       AND archived_at IS NULL ORDER BY (pulls=0) DESC, imba_found DESC,
                       valid_found DESC, best_rub_per_100wh ASC, id DESC LIMIT 500)""",
                     (stamp, source, source))
