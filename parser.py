"""Marketplace orchestration with live progress and per-query yield tracking."""
from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone

import db
from filter import evaluate_listing
from notifier import send_push
from parsers.browser import SOURCE_HEALTH, fetch as fetch_browser
from query_miner import SOURCES, record_query_result, select_queries

RUNTIME = {
    "started_at": None,
    "active_source": None,
    "active_query": None,
    "pages_this_run": 0,
    "last_scan_finished_at": None,
}


def get_runtime() -> dict:
    return {**RUNTIME, "source_health": {key: value.copy() for key, value in SOURCE_HEALTH.items()}}


def _set_progress(source: str, query: str):
    RUNTIME["active_source"] = source
    RUNTIME["active_query"] = query


def run_scan():
    db.init_db()
    total_new = 0
    RUNTIME.update({"started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                    "active_source": None, "active_query": None, "pages_this_run": 0})
    for source in SOURCES:
        run_started = time.monotonic()
        run_id = db.start_run(source)
        found = new = pages = 0
        query_specs = select_queries(source, limit=3)
        detail_jobs = db.next_detail_jobs(source, limit=3)
        try:
            RUNTIME["active_source"] = source
            listings = asyncio.run(fetch_browser(source, query_specs, detail_jobs, _set_progress))
            page_listings = [x for x in listings if not x.get("_detail_item_id")]
            found = len(page_listings)
            pages = len(query_specs)
            RUNTIME["pages_this_run"] += pages
            query_listing_groups = {q["id"]: [] for q in query_specs}
            valid_groups = {q["id"]: [] for q in query_specs}
            for result in listings:
                if result.get("_detail_item_id"):
                    if result.get("_detail_error"):
                        db.complete_detail(result["_detail_item_id"], error=result["_detail_error"])
                    else:
                        db.complete_detail(result["_detail_item_id"], result.get("_detail_description", ""))
                    continue
                query_id = result.get("query_id")
                if query_id in query_listing_groups:
                    query_listing_groups[query_id].append(result)
                result["source"] = source
                if not result.get("city") and result.get("region") not in (None, "country", "россия", "all"):
                    result["city"] = result["region"]
                previous_price = db.previous_price(result["url"])
                evaluated = evaluate_listing(result, known_price=previous_price)
                if not evaluated.get("shortlist") and not evaluated.get("needs_detail"):
                    continue
                if evaluated.get("shortlist") and query_id in valid_groups:
                    valid_groups[query_id].append(evaluated)
                item_id, inserted, _previous, dropped = db.save_item(evaluated)
                new += int(inserted)
                if evaluated.get("needs_detail") or (
                    evaluated.get("rub_per_100wh") is not None and evaluated["rub_per_100wh"] <= 1550
                ) or (evaluated.get("seller_type") == "private" and evaluated.get("ah") is None):
                    priority = max(0.0, 1800.0 - float(evaluated.get("rub_per_100wh") or 1600))
                    priority += 200 if evaluated.get("seller_type") == "private" else 0
                    db.queue_detail(item_id, priority)
                if dropped and not evaluated.get("flags", {}).get("is_range") and (evaluated.get("wh") or 0) >= 2500:
                    # Preserve the re-listing discount as a yield signal after upsert.
                    evaluated["is_imba"] = True
                    with db.connect() as conn:
                        conn.execute("UPDATE items SET is_imba=1 WHERE id=?", (item_id,))
                if (inserted and evaluated.get("is_imba")) or (dropped and evaluated.get("is_imba")):
                    send_push("Выгодный лот 72V", f"{evaluated['title']} — {evaluated.get('effective_price')} ₽; "
                              f"{evaluated.get('rub_per_100wh')} ₽/100 Вт·ч", evaluated["url"], "urgent")
            for query in query_specs:
                RUNTIME["active_query"] = query["query_text"]
                record_query_result(query["id"], query_listing_groups[query["id"]], valid_groups[query["id"]])
            status = "captcha_cooldown" if SOURCE_HEALTH.get(source, {}).get("status") == "captcha_cooldown" else "ok"
            db.finish_run(run_id, found, new, status, pages=pages, duration=time.monotonic() - run_started)
            total_new += new
        except Exception as exc:
            db.finish_run(run_id, found, new, "error", str(exc)[:1000], pages=pages,
                          duration=time.monotonic() - run_started)
    RUNTIME.update({"active_source": None, "active_query": None,
                    "last_scan_finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds")})
    return total_new


if __name__ == "__main__":
    db.init_db()
    print(f"Added: {run_scan()}")
