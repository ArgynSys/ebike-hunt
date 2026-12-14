"""Background CPU and image maintenance outside the browser scan path."""
from __future__ import annotations

import io
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from urllib.parse import urlsplit

import requests

import db
from filter import evaluate_listing

POOL = ThreadPoolExecutor(max_workers=3, thread_name_prefix="ebike-worker")
IMAGE_HOST_SUFFIXES = ("avito.ru", "avito.st", "wb.ru", "wildberries.ru", "ozon.ru", "ozone.ru",
                       "aliexpress.ru", "alicdn.com", "aliexpress-media.com")


def recalculate_scores() -> int:
    with db.connect() as conn:
        rows = [dict(row) for row in conn.execute("SELECT * FROM items")]
    updated = 0
    for row in rows:
        evaluated = evaluate_listing({
            "source": row["source"], "url": row["url"], "title": row["title"], "price": row["price"],
            "snippet": row["snippet"], "description": row["description"], "category": row["category"],
            "seller_type": row["seller_type"], "city": row["city"], "image_url": row["image_url"],
        })
        if row.get("detail_fetched_at"):
            evaluated["needs_detail"] = False
        needs_detail = bool(evaluated.get("needs_detail"))
        with db.connect() as conn:
            conn.execute("""UPDATE items SET category=?,effective_price=?,ah=?,wh=?,rub_per_100wh=?,is_imba=?,flags=?,
                           gain_pct=?,net_upgrade_cost=?,drop_pct=MAX(drop_pct,?),tags=?,build_price=?,bms_a=?,
                           chemistry=?,dimensions=?,city=COALESCE(city,?),delivery_available=?,is_rejected=?,detail_pending=? WHERE id=?""",
                         (evaluated.get("category"), evaluated.get("effective_price"), evaluated.get("ah"), evaluated.get("wh"),
                          evaluated.get("rub_per_100wh"), int(evaluated.get("is_imba", False)),
                          json.dumps(evaluated.get("flags", {}), ensure_ascii=False),
                          evaluated.get("gain_pct"), evaluated.get("net_upgrade_cost"), evaluated.get("drop_pct", 0),
                          json.dumps(evaluated.get("tags", []), ensure_ascii=False),
                          evaluated.get("build_price"), evaluated.get("bms_a"), evaluated.get("chemistry"),
                          evaluated.get("dimensions"), evaluated.get("city"),
                          int(bool(evaluated.get("delivery_available"))),
                          int(not evaluated.get("shortlist", False) and not needs_detail), int(needs_detail), row["id"]))
        if needs_detail:
            db.queue_detail(row["id"], 500)
        updated += 1
    return updated


def apply_quality_migration() -> int:
    """Rescore existing rows once and restart UCB aggregates without deleting history."""
    with db.connect() as conn:
        if conn.execute("SELECT 1 FROM app_meta WHERE key='scoring_v3_since'").fetchone():
            return 0
    updated = recalculate_scores()
    stamp = datetime.now(UTC).isoformat(timespec="microseconds")
    with db.connect() as conn:
        # These aggregate columns only contain rewards from the old, permissive
        # scorer. Preserve query_runs as an audit trail; telemetry ignores rows
        # before this version marker and UCB starts with clean pull counts.
        conn.execute("""UPDATE queries SET pulls=0,valid_found=0,imba_found=0,private_found=0,
                       best_rub_per_100wh=NULL,last_run_at=NULL,zero_streak=0,cooldown_until=NULL""")
        conn.execute("""UPDATE detail_queue SET status='cancelled',updated_at=?
                       WHERE status IN ('queued','error','fetching') AND item_id IN
                       (SELECT id FROM items WHERE is_rejected=1)""", (stamp,))
        conn.execute("INSERT OR IGNORE INTO app_meta(key,value) VALUES('scoring_v3_since',?)", (stamp,))
    return updated


def rebuild_fts() -> bool:
    with db.connect() as conn:
        try:
            conn.execute("INSERT INTO items_fts(items_fts) VALUES('rebuild')")
            conn.execute("INSERT INTO items_fts(items_fts) VALUES('optimize')")
            return True
        except sqlite3.OperationalError:
            return False


def _dhash(image_bytes: bytes) -> tuple[str, int, int] | None:
    try:
        from PIL import Image, ImageOps
        image = Image.open(io.BytesIO(image_bytes))
        width, height = image.size
        if width <= 0 or height <= 0 or width * height > 40_000_000:
            return None
        image = image.convert("RGB")
        gray = ImageOps.grayscale(image).resize((9, 8))
        pixels = list(gray.getdata())
        bits = 0
        for y in range(8):
            for x in range(8):
                bits = (bits << 1) | int(pixels[y * 9 + x] > pixels[y * 9 + x + 1])
        return f"{bits:016x}", width, height
    except Exception:
        return None


def enrich_images(limit: int = 80) -> int:
    with db.connect() as conn:
        rows = conn.execute("""SELECT id,image_url FROM items WHERE is_rejected=0 AND detail_pending=0 AND image_url IS NOT NULL
                             AND image_hash IS NULL ORDER BY last_seen_at DESC LIMIT ?""", (limit,)).fetchall()
    def fetch_hash(row):
        try:
            parts = urlsplit(row["image_url"] or "")
            host = (parts.hostname or "").lower().rstrip(".")
            if parts.scheme not in {"http", "https"} or not any(host == suffix or host.endswith("." + suffix)
                                                                  for suffix in IMAGE_HOST_SUFFIXES):
                return None
            chunks, size = [], 0
            with requests.get(row["image_url"], timeout=12, headers={"User-Agent": "Ebike-Hunt/1.0"},
                              stream=True, allow_redirects=False) as response:
                response.raise_for_status()
                for chunk in response.iter_content(64 * 1024):
                    size += len(chunk)
                    if size > 8_000_000:
                        return None
                    chunks.append(chunk)
            data = _dhash(b"".join(chunks))
            if data:
                return row["id"], data
        except requests.RequestException:
            return None
        return None

    updated = 0
    with ThreadPoolExecutor(max_workers=8, thread_name_prefix="image-fetch") as image_pool:
        futures = [image_pool.submit(fetch_hash, row) for row in rows]
        for future in as_completed(futures):
            result = future.result()
            if not result:
                continue
            item_id, data = result
            with db.connect() as conn:
                conn.execute("UPDATE items SET image_hash=?,image_width=?,image_height=? WHERE id=?",
                             (*data, item_id))
            db.merge_image_relisting(item_id)
            updated += 1
    return updated


def run_maintenance() -> dict:
    """Run independent CPU, FTS, and preview-image jobs in a bounded thread pool."""
    tasks = {"rescored": POOL.submit(recalculate_scores),
             "fts": POOL.submit(rebuild_fts),
             "images": POOL.submit(enrich_images)}
    return {name: future.result() for name, future in tasks.items()}
