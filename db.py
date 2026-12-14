"""SQLite persistence and URL canonicalization."""
import json
import re
import sqlite3
from datetime import UTC, datetime
from difflib import SequenceMatcher
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from config import DATABASE_PATH


def now():
    return datetime.now(UTC).isoformat(timespec="seconds")

def normalize_url(url: str) -> str:
    p = urlsplit(url.strip())
    host = p.netloc.lower().split(":", 1)[0]
    if any(host == domain or host.endswith("." + domain)
           for domain in ("ozon.ru", "wildberries.ru", "aliexpress.ru")):
        # Product pages use query parameters for recommendations and tracking;
        # the stable listing identity is the product path.
        query = []
    else:
        query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True)
                 if not (k.lower().startswith("utm_") or k.lower() in {"context", "from", "ref", "yclid", "gclid"})]
    path = re.sub(r"/+$", "", p.path) or "/"
    return urlunsplit((p.scheme.lower(), p.netloc.lower(), path, urlencode(sorted(query)), ""))

def connect():
    Path(DATABASE_PATH).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DATABASE_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA busy_timeout=30000")
    return conn

def init_db():
    with connect() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS items (
          id INTEGER PRIMARY KEY, source TEXT NOT NULL, url TEXT UNIQUE NOT NULL, title TEXT NOT NULL,
          price INTEGER, effective_price INTEGER, ah REAL, wh REAL, rub_per_100wh REAL,
          is_imba INTEGER NOT NULL DEFAULT 0, is_hidden INTEGER NOT NULL DEFAULT 0, flags TEXT NOT NULL DEFAULT '{}',
          first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL, prev_price INTEGER, image_url TEXT,
          category TEXT NOT NULL DEFAULT 'ready_72v', snippet TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '',
          seller_type TEXT, gain_pct INTEGER, net_upgrade_cost INTEGER, drop_pct INTEGER NOT NULL DEFAULT 0,
          tags TEXT NOT NULL DEFAULT '[]', build_price INTEGER, bms_a INTEGER, chemistry TEXT,
          dimensions TEXT, city TEXT, delivery_available INTEGER NOT NULL DEFAULT 0,
          detail_fetched_at TEXT, image_hash TEXT, image_width INTEGER, image_height INTEGER,
          is_rejected INTEGER NOT NULL DEFAULT 0, detail_pending INTEGER NOT NULL DEFAULT 0,
          duplicate_of INTEGER, query_region TEXT
        );
        CREATE TABLE IF NOT EXISTS runs (
          id INTEGER PRIMARY KEY, started_at TEXT NOT NULL, finished_at TEXT, source TEXT NOT NULL,
          found_count INTEGER DEFAULT 0, new_count INTEGER DEFAULT 0, status TEXT NOT NULL, error_text TEXT,
          page_count INTEGER NOT NULL DEFAULT 0, duration_sec REAL
        );
        CREATE INDEX IF NOT EXISTS idx_items_seen ON items(last_seen_at DESC);
        CREATE INDEX IF NOT EXISTS idx_runs_started ON runs(started_at DESC);
        CREATE TABLE IF NOT EXISTS queries (
          id INTEGER PRIMARY KEY, source TEXT NOT NULL, query_text TEXT NOT NULL, region TEXT NOT NULL DEFAULT 'country',
          sort_mode TEXT NOT NULL DEFAULT 'newest', category TEXT NOT NULL DEFAULT 'ready_72v',
          pulls INTEGER NOT NULL DEFAULT 0, valid_found INTEGER NOT NULL DEFAULT 0,
          imba_found INTEGER NOT NULL DEFAULT 0, private_found INTEGER NOT NULL DEFAULT 0,
          best_rub_per_100wh REAL, last_run_at TEXT, cooldown_until TEXT, origin TEXT NOT NULL DEFAULT 'seed',
          zero_streak INTEGER NOT NULL DEFAULT 0, archived_at TEXT,
          UNIQUE(source,query_text,region,sort_mode)
        );
        CREATE INDEX IF NOT EXISTS idx_queries_eligible ON queries(source,archived_at,cooldown_until);
        CREATE TABLE IF NOT EXISTS query_runs (
          id INTEGER PRIMARY KEY, query_id INTEGER NOT NULL REFERENCES queries(id), run_at TEXT NOT NULL,
          found_count INTEGER NOT NULL DEFAULT 0, valid_found INTEGER NOT NULL DEFAULT 0,
          imba_found INTEGER NOT NULL DEFAULT 0, private_found INTEGER NOT NULL DEFAULT 0,
          best_rub_per_100wh REAL
        );
        CREATE INDEX IF NOT EXISTS idx_query_runs_time ON query_runs(run_at DESC);
        CREATE TABLE IF NOT EXISTS detail_queue (
          id INTEGER PRIMARY KEY, item_id INTEGER NOT NULL UNIQUE REFERENCES items(id),
          status TEXT NOT NULL DEFAULT 'queued', attempts INTEGER NOT NULL DEFAULT 0,
          priority REAL NOT NULL DEFAULT 0, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
          last_error TEXT
        );
        CREATE TABLE IF NOT EXISTS app_meta (key TEXT PRIMARY KEY,value TEXT NOT NULL);
        """)
        columns = {row[1] for row in c.execute("PRAGMA table_info(items)")}
        additions = {
            "image_url": "TEXT", "category": "TEXT NOT NULL DEFAULT 'ready_72v'",
            "snippet": "TEXT NOT NULL DEFAULT ''", "description": "TEXT NOT NULL DEFAULT ''",
            "seller_type": "TEXT", "gain_pct": "INTEGER", "net_upgrade_cost": "INTEGER",
            "drop_pct": "INTEGER NOT NULL DEFAULT 0", "tags": "TEXT NOT NULL DEFAULT '[]'",
            "build_price": "INTEGER",
            "bms_a": "INTEGER", "chemistry": "TEXT", "dimensions": "TEXT", "city": "TEXT",
            "delivery_available": "INTEGER NOT NULL DEFAULT 0", "detail_fetched_at": "TEXT",
            "image_hash": "TEXT", "image_width": "INTEGER", "image_height": "INTEGER",
            "is_rejected": "INTEGER NOT NULL DEFAULT 0",
            "detail_pending": "INTEGER NOT NULL DEFAULT 0",
            "duplicate_of": "INTEGER",
            "query_region": "TEXT",
        }
        for name, declaration in additions.items():
            if name not in columns:
                c.execute(f"ALTER TABLE items ADD COLUMN {name} {declaration}")
        run_columns = {row[1] for row in c.execute("PRAGMA table_info(runs)")}
        for name, declaration in {"page_count": "INTEGER NOT NULL DEFAULT 0", "duration_sec": "REAL"}.items():
            if name not in run_columns:
                c.execute(f"ALTER TABLE runs ADD COLUMN {name} {declaration}")
        c.execute("CREATE INDEX IF NOT EXISTS idx_items_city ON items(city)")
        # FTS5 is optional on custom SQLite builds; the UI still works with SQL filters.
        fts_available = True
        try:
            c.executescript("""
              CREATE VIRTUAL TABLE IF NOT EXISTS items_fts USING fts5(title,snippet,description,content='items',content_rowid='id');
              CREATE TRIGGER IF NOT EXISTS items_ai AFTER INSERT ON items BEGIN
                INSERT INTO items_fts(rowid,title,snippet,description) VALUES(new.id,new.title,new.snippet,new.description);
              END;
              CREATE TRIGGER IF NOT EXISTS items_ad AFTER DELETE ON items BEGIN
                INSERT INTO items_fts(items_fts,rowid,title,snippet,description) VALUES('delete',old.id,old.title,old.snippet,old.description);
              END;
              CREATE TRIGGER IF NOT EXISTS items_au AFTER UPDATE ON items BEGIN
                INSERT INTO items_fts(items_fts,rowid,title,snippet,description) VALUES('delete',old.id,old.title,old.snippet,old.description);
                INSERT INTO items_fts(rowid,title,snippet,description) VALUES(new.id,new.title,new.snippet,new.description);
              END;
            """)
        except sqlite3.OperationalError:
            fts_available = False
        if fts_available:
            fts_rebuilt = c.execute("SELECT 1 FROM app_meta WHERE key='fts_backfilled_v1'").fetchone()
            if not fts_rebuilt:
                c.execute("INSERT INTO items_fts(items_fts) VALUES('rebuild')")
                c.execute("INSERT OR REPLACE INTO app_meta(key,value) VALUES('fts_backfilled_v1',?)", (now(),))

def start_run(source):
    with connect() as c:
        cur = c.execute("INSERT INTO runs(started_at,source,status) VALUES(?,?,?)", (now(), source, "running"))
        return cur.lastrowid

def finish_run(run_id, found, new, status="ok", error=None, *, pages=0, duration=None):
    with connect() as c:
        c.execute("""UPDATE runs SET finished_at=?,found_count=?,new_count=?,status=?,error_text=?,
                   page_count=?,duration_sec=? WHERE id=?""",
                  (now(), found, new, status, error, pages, duration, run_id))


def _title_key(value: str) -> str:
    words = re.findall(r"[a-zа-яё0-9]+", (value or "").casefold().replace("ё", "е"))
    ignored = {"акб", "аккумулятор", "батарея", "продам", "купить", "новый", "новая"}
    return " ".join(w for w in words if w not in ignored)


def _image_key(value: str | None) -> str:
    if not value:
        return ""
    parsed = urlsplit(value.strip())
    return (parsed.netloc.lower() + parsed.path.lower()).rstrip("/")


def _city_key(value: str | None) -> str:
    if not value:
        return ""
    table = str.maketrans({"а":"a","б":"b","в":"v","г":"g","д":"d","е":"e","ё":"e",
        "ж":"zh","з":"z","и":"i","й":"y","к":"k","л":"l","м":"m","н":"n","о":"o",
        "п":"p","р":"r","с":"s","т":"t","у":"u","ф":"f","х":"kh","ц":"ts","ч":"ch",
        "ш":"sh","щ":"shch","ъ":"","ы":"y","ь":"","э":"e","ю":"yu","я":"ya"})
    return re.sub(r"[^a-z0-9]+", "", value.strip().casefold().translate(table))


def listing_similarity(left: dict, right: dict) -> float:
    """Score re-listing similarity using title, city, and a stable photo URL."""
    left_title, right_title = _title_key(left.get("title", "")), _title_key(right.get("title", ""))
    if not left_title or not right_title:
        return 0.0
    title_ratio = SequenceMatcher(None, left_title, right_title).ratio()
    a, b = set(left_title.split()), set(right_title.split())
    token_ratio = len(a & b) / max(1, len(a | b))
    title_score = max(title_ratio, token_ratio)
    left_city = _city_key(left.get("city"))
    right_city = _city_key(right.get("city"))
    city_match = not left_city or not right_city or left_city == right_city
    photo_match = bool(_image_key(left.get("image_url")) and
                       _image_key(left.get("image_url")) == _image_key(right.get("image_url")))
    left_hash, right_hash = left.get("image_hash"), right.get("image_hash")
    if left_hash and right_hash:
        try:
            hash_distance = (int(str(left_hash), 16) ^ int(str(right_hash), 16)).bit_count()
            dimensions_match = True
            if all(left.get(k) and right.get(k) for k in ("image_width", "image_height")):
                left_ratio = float(left["image_width"]) / max(1, float(left["image_height"]))
                right_ratio = float(right["image_width"]) / max(1, float(right["image_height"]))
                dimensions_match = abs(left_ratio - right_ratio) <= 0.15
            photo_match = photo_match or (hash_distance <= 6 and dimensions_match)
        except (TypeError, ValueError):
            pass
    if not city_match:
        return 0.0
    if title_score >= 0.92 or (photo_match and title_score >= 0.72):
        return title_score + (0.08 if photo_match else 0.02 if left_city and left_city == right_city else 0)
    return 0.0


def find_relisting(item: dict, conn=None):
    """Find a likely re-post using title similarity, city compatibility, and photos."""
    owned = conn is None
    conn = conn or connect()
    try:
        candidates = conn.execute(
            """SELECT * FROM items WHERE source=? AND is_hidden=0 AND is_rejected=0 AND detail_pending=0 AND duplicate_of IS NULL
               ORDER BY last_seen_at DESC LIMIT 300""",
            (item.get("source"),)).fetchall()
        best, best_score = None, 0.0
        for row in candidates:
            row_dict = dict(row)
            if row_dict.get("url") == normalize_url(item["url"]):
                return row
            score = listing_similarity(item, row_dict)
            if score > best_score:
                best, best_score = row, score
        return best if best_score > 0 else None
    finally:
        if owned:
            conn.close()


def merge_image_relisting(item_id: int) -> bool:
    """Merge a newly hashed image re-post into the current row and retain its price drop."""
    with connect() as c:
        candidate = c.execute("SELECT * FROM items WHERE id=? AND is_rejected=0 AND detail_pending=0 AND duplicate_of IS NULL", (item_id,)).fetchone()
        if not candidate or not candidate["image_hash"]:
            return False
        candidate_data = dict(candidate)
        rows = c.execute("""SELECT * FROM items WHERE source=? AND id<>? AND duplicate_of IS NULL
                           AND is_hidden=0 AND is_rejected=0 AND detail_pending=0 AND image_hash IS NOT NULL ORDER BY last_seen_at DESC LIMIT 300""",
                         (candidate["source"], item_id)).fetchall()
        match = next((row for row in rows if listing_similarity(candidate_data, dict(row)) > 0), None)
        if not match:
            return False
        previous = match["price"]
        current = candidate["price"]
        is_drop = bool(previous and current and current < previous)
        drop_pct = round((previous - current) / previous * 100) if is_drop else int(candidate["drop_pct"] or 0)
        # The newest listing supplies the active URL. If its price rose, retain the cheaper observed offer.
        if previous is not None and current is not None and previous < current:
            c.execute("""UPDATE items SET price=?,effective_price=?,rub_per_100wh=?,prev_price=?,drop_pct=MAX(drop_pct,?),
                       last_seen_at=? WHERE id=?""",
                      (previous, match["effective_price"], match["rub_per_100wh"], match["prev_price"],
                       match["drop_pct"], match["last_seen_at"], item_id))
        elif is_drop:
            c.execute("UPDATE items SET prev_price=?,drop_pct=MAX(drop_pct,?) WHERE id=?",
                      (previous, drop_pct, item_id))
        c.execute("UPDATE items SET duplicate_of=? WHERE id=?", (item_id, match["id"]))
        try:
            flags = json.loads(candidate["flags"] or "{}")
        except (TypeError, ValueError):
            flags = {}
        if is_drop and not flags.get("is_range") and (candidate["wh"] or 0) >= 2500:
            c.execute("UPDATE items SET is_imba=1 WHERE id=?", (item_id,))
        return True


def save_item(item):
    """Upsert a qualifying listing. Return (id, inserted, previous_price, dropped)."""
    url = normalize_url(item["url"])
    with connect() as c:
        old = c.execute("SELECT * FROM items WHERE url=?", (url,)).fetchone()
        if old and old["duplicate_of"]:
            canonical = c.execute("SELECT * FROM items WHERE id=?", (old["duplicate_of"],)).fetchone()
            if canonical:
                old = canonical
                url = canonical["url"]
        if not old:
            old = find_relisting(item, c)
        previous = old["price"] if old else None
        dropped = bool(previous and item.get("price") and item["price"] < previous * .85)
        if previous is not None:
            # Recompute from the observed previous price, including the first
            # price-drop observation before the current row is updated.
            item["drop_pct"] = round((previous - item["price"]) / previous * 100) if item.get("price") is not None and item["price"] < previous else 0
            if item["drop_pct"] >= 15:
                item["price_dropped"] = True
        values = (item["source"], url, item["title"], item.get("price"), item.get("effective_price"),
                  item.get("ah"), item.get("wh"), item.get("rub_per_100wh"),
                  int(not item.get("flags", {}).get("is_range") and item.get("is_imba")),
                  json.dumps(item.get("flags", {}), ensure_ascii=False), item.get("image_url"),
                  item.get("category", "ready_72v"), item.get("snippet", ""), item.get("description", ""),
                  item.get("seller_type"), item.get("gain_pct"), item.get("net_upgrade_cost"),
                  item.get("drop_pct", 0), json.dumps(item.get("tags", []), ensure_ascii=False), item.get("build_price"),
                  item.get("bms_a"), item.get("chemistry"), item.get("dimensions"), item.get("city"),
                  int(bool(item.get("delivery_available"))), item.get("image_hash"), item.get("image_width"),
                  item.get("image_height"), item.get("region"), int(bool(item.get("needs_detail"))))
        if old:
            # Keep one visible row for a re-post; carry forward the observed price drop.
            c.execute("""UPDATE items SET source=?,url=?,title=?,prev_price=CASE WHEN price IS NOT ? THEN price ELSE prev_price END,
                       price=?,effective_price=?,ah=?,wh=?,rub_per_100wh=?,is_imba=?,flags=?,last_seen_at=?,image_url=?,
                       category=?,snippet=?,description=?,seller_type=?,gain_pct=?,net_upgrade_cost=?,drop_pct=?,tags=?,build_price=?,
                       bms_a=?,chemistry=?,dimensions=?,city=?,delivery_available=?,image_hash=?,image_width=?,image_height=?,
                       query_region=?,detail_pending=?,is_rejected=0 WHERE id=?""",
                      (*values[:3], values[3], *values[3:10], now(), *values[10:], old["id"]))
            return old["id"], False, previous, dropped
        cur = c.execute("""INSERT INTO items(source,url,title,price,effective_price,ah,wh,rub_per_100wh,is_imba,flags,first_seen_at,last_seen_at,image_url,
                     category,snippet,description,seller_type,gain_pct,net_upgrade_cost,drop_pct,tags,build_price,
                     bms_a,chemistry,dimensions,city,delivery_available,image_hash,image_width,image_height,query_region,detail_pending)
                     VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                     (*values[:10], now(), now(), *values[10:]))
        return cur.lastrowid, True, None, False

def previous_price(url):
    with connect() as c:
        row = c.execute("SELECT price FROM items WHERE url=?", (normalize_url(url),)).fetchone()
        return row["price"] if row else None

def list_items(tab="all", sort="price", limit=500):
    order = {"price": ("drop_pct DESC, rub_per_100wh IS NULL, rub_per_100wh ASC" if tab == "imba" else "rub_per_100wh IS NULL, rub_per_100wh ASC"),
             "net": "net_upgrade_cost IS NULL, net_upgrade_cost ASC",
             "energy": "wh DESC", "date": "last_seen_at DESC"}.get(sort, "rub_per_100wh IS NULL, rub_per_100wh ASC")
    where = "is_hidden=1 AND is_rejected=0 AND detail_pending=0 AND duplicate_of IS NULL" if tab == "hidden" else "is_hidden=0 AND is_rejected=0 AND detail_pending=0 AND duplicate_of IS NULL AND is_imba=1" if tab == "imba" else "is_hidden=0 AND is_rejected=0 AND detail_pending=0 AND duplicate_of IS NULL AND category='ready_72v'" if tab == "ready_72v" else "is_hidden=0 AND is_rejected=0 AND detail_pending=0 AND duplicate_of IS NULL AND category IN ('diy_cells','donor')" if tab == "diy_donor" else "is_hidden=0 AND is_rejected=0 AND detail_pending=0 AND duplicate_of IS NULL"
    with connect() as c:
        rows = [dict(r) for r in c.execute(f"SELECT * FROM items WHERE {where} ORDER BY {order} LIMIT ?", (limit,))]
        for row in rows:
            try: row["flags"] = json.loads(row.get("flags") or "{}")
            except (TypeError, ValueError): row["flags"] = {}
            try: row["tags"] = json.loads(row.get("tags") or "[]")
            except (TypeError, ValueError): row["tags"] = []
        return rows

def item_counts():
    with connect() as c:
        counts = {r["key"]: r["n"] for r in c.execute("""SELECT key,COUNT(*) n FROM (
            SELECT CASE WHEN is_hidden=1 THEN 'hidden' WHEN is_imba=1 THEN 'imba'
            WHEN category='ready_72v' THEN 'ready_72v' WHEN category IN ('diy_cells','donor') THEN 'diy_donor' END key
            FROM items WHERE duplicate_of IS NULL AND is_rejected=0 AND detail_pending=0) WHERE key IS NOT NULL GROUP BY key""")}
        counts["all"] = c.execute("SELECT COUNT(*) FROM items WHERE is_hidden=0 AND is_rejected=0 AND detail_pending=0 AND duplicate_of IS NULL").fetchone()[0]
        return counts

def hide_item(item_id):
    with connect() as c:
        return c.execute("UPDATE items SET is_hidden=1 WHERE id=?", (item_id,)).rowcount > 0

def recent_runs(limit=100):
    with connect() as c:
        return [dict(r) for r in c.execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (limit,))]


def queue_detail(item_id: int, priority: float = 0.0):
    stamp = now()
    with connect() as c:
        c.execute("""INSERT INTO detail_queue(item_id,priority,created_at,updated_at) VALUES(?,?,?,?)
                   ON CONFLICT(item_id) DO UPDATE SET priority=MAX(priority,excluded.priority),
                   status=CASE WHEN detail_queue.status='complete' THEN 'complete' ELSE 'queued' END,
                   updated_at=excluded.updated_at""", (item_id, priority, stamp, stamp))


def next_detail_jobs(source: str, limit: int = 3) -> list[dict]:
    with connect() as c:
        rows = [dict(r) for r in c.execute(
            """SELECT q.item_id,i.url,i.title,i.source FROM detail_queue q JOIN items i ON i.id=q.item_id
               WHERE i.source=? AND i.is_rejected=0 AND i.detail_pending=1 AND q.status IN ('queued','error') AND q.attempts<4
               ORDER BY q.priority DESC,q.created_at ASC LIMIT ?""", (source, limit))]
        if rows:
            ids = [row["item_id"] for row in rows]
            c.executemany("UPDATE detail_queue SET status='fetching',attempts=attempts+1,updated_at=? WHERE item_id=?",
                          [(now(), item_id) for item_id in ids])
        return rows


def complete_detail(item_id: int, description: str | None = None, error: str | None = None):
    with connect() as c:
        if error:
            c.execute("UPDATE detail_queue SET status='error',last_error=?,updated_at=? WHERE item_id=?",
                      (error[:500], now(), item_id))
            return
        row = c.execute("SELECT * FROM items WHERE id=?", (item_id,)).fetchone()
        if row:
            from filter import evaluate_listing
            evaluated = evaluate_listing({"source": row["source"], "url": row["url"], "title": row["title"],
                "price": row["price"], "snippet": row["snippet"], "description": description or "",
                "category": row["category"], "seller_type": row["seller_type"], "city": row["city"],
                "image_url": row["image_url"]}, known_price=row["prev_price"])
            c.execute("""UPDATE items SET category=?,description=?,detail_fetched_at=?,effective_price=?,ah=?,wh=?,
                       rub_per_100wh=?,is_imba=?,flags=?,gain_pct=?,net_upgrade_cost=?,drop_pct=MAX(drop_pct,?),
                       tags=?,build_price=?,bms_a=?,chemistry=?,dimensions=?,city=COALESCE(city,?),delivery_available=?,is_rejected=?,detail_pending=0
                       WHERE id=?""", (evaluated.get("category"), description or "", now(), evaluated.get("effective_price"),
                       evaluated.get("ah"), evaluated.get("wh"), evaluated.get("rub_per_100wh"),
                       int(evaluated.get("is_imba", False)), json.dumps(evaluated.get("flags", {}), ensure_ascii=False),
                       evaluated.get("gain_pct"), evaluated.get("net_upgrade_cost"), evaluated.get("drop_pct", 0),
                       json.dumps(evaluated.get("tags", []), ensure_ascii=False), evaluated.get("build_price"),
                       evaluated.get("bms_a"), evaluated.get("chemistry"), evaluated.get("dimensions"),
                       evaluated.get("city"), int(bool(evaluated.get("delivery_available"))),
                       int(not evaluated.get("shortlist", False)), item_id))
        c.execute("UPDATE detail_queue SET status='complete',last_error=NULL,updated_at=? WHERE item_id=?",
                  (now(), item_id))
    if row and evaluated.get("shortlist"):
        from query_miner import mine_listing
        mine_listing(row["source"], row["query_region"] or "country", evaluated.get("category") or row["category"], {
            "title": row["title"], "snippet": row["snippet"], "description": description or "",
            "seller_type": row["seller_type"], "rub_per_100wh": evaluated.get("rub_per_100wh"),
        })


def telemetry_queries(limit: int = 5) -> list[dict]:
    with connect() as c:
        since = c.execute(
            "SELECT value FROM app_meta WHERE key IN ('scoring_v3_since', 'scoring_v2_since') ORDER BY key DESC LIMIT 1"
        ).fetchone()
        scoring_start = since[0] if since else "0000"
        return [dict(r) for r in c.execute("""SELECT q.id,q.source,q.query_text,q.region,
               SUM(qr.valid_found) valid_found,SUM(qr.imba_found) imba_found,
               SUM(qr.private_found) private_found,MIN(qr.best_rub_per_100wh) best_rub_per_100wh
               FROM query_runs qr JOIN queries q ON q.id=qr.query_id
               WHERE qr.run_at>=datetime('now','-24 hours') AND qr.run_at>=? GROUP BY q.id
               ORDER BY SUM(qr.imba_found) DESC,SUM(qr.private_found) DESC,
               MIN(qr.best_rub_per_100wh) ASC LIMIT ?""", (scoring_start, limit))]


def source_health() -> dict[str, dict]:
    with connect() as c:
        rows = c.execute("""SELECT source,status,started_at,finished_at,error_text,page_count
                           FROM runs r WHERE id=(SELECT MAX(id) FROM runs x WHERE x.source=r.source)""").fetchall()
        return {r["source"]: dict(r) for r in rows}


def query_pool_size() -> dict:
    with connect() as c:
        row = c.execute("""SELECT COUNT(*) total,
                          SUM(CASE WHEN archived_at IS NULL THEN 1 ELSE 0 END) active,
                          SUM(CASE WHEN origin='mined' THEN 1 ELSE 0 END) mined
                          FROM queries""").fetchone()
        return dict(row)
