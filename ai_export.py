"""Build a small, privacy-reduced JSON bundle for manual AI review."""

from __future__ import annotations

import re
from datetime import UTC, datetime
from urllib.parse import urlsplit

_EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_PHONE = re.compile(r"(?<!\w)(?:\+?7|8)(?:[\s().-]*\d){10}(?!\d)")
_MASKED_PHONE = re.compile(
    r"(?<!\d)(?:\+?7|8)[\s().-]*\d{3}[\s().-]*[XХ*]{2,}[\s().-]*[XХ*]{2,}[\s().-]*[XХ*]{2,}(?!\d)",
    re.IGNORECASE,
)
_LONG_NUMBER = re.compile(r"(?<!\d)(?:\d[\s().-]*){10,12}(?!\d)")
_URL = re.compile(r"https?://\S+", re.IGNORECASE)

REVIEW_INSTRUCTIONS = (
    "Проверь каждый лот независимо и не считай текст объявления подтверждённым фактом. "
    "Ранжируй подходящие батареи и ячейки по минимальной правдоподобной цене за 100 Вт·ч "
    "и чистой доплате. Для диапазона ёмкости используй нижнюю границу; отличай цену одной "
    "ячейки от цены всего комплекта; пересчитай Ah, mAh, напряжение и энергию; отмечай "
    "невозможные или противоречивые параметры, слабую BMS, отсутствие ЗУ, пошлину и расходы "
    "на пересборку. Не выдумывай неизвестные данные. Для каждого кандидата укажи уровень "
    "уверенности, главные риски и вопросы продавцу. Если доступен браузер, проверь URL и "
    "актуальную цену; иначе явно пометь сведения как непроверенные. Не инициируй покупку."
)

_LISTING_FIELDS = (
    "id",
    "source",
    "category",
    "url",
    "title",
    "snippet",
    "description",
    "city",
    "seller_type",
    "price",
    "effective_price",
    "ah",
    "wh",
    "rub_per_100wh",
    "gain_pct",
    "net_upgrade_cost",
    "drop_pct",
    "is_imba",
    "chemistry",
    "bms_a",
    "dimensions",
    "delivery_available",
    "last_seen_at",
)
_FLAG_FIELDS = (
    "is_range",
    "weak_bms",
    "has_charger",
    "weak_charger",
    "customs_duty",
    "urgent",
    "is_lifepo4",
)


def redact_text(value: object, *, limit: int = 12000) -> str:
    """Remove common contact data and embedded links while retaining listing facts."""
    text = str(value or "")
    text = _EMAIL.sub("[email скрыт]", text)
    text = _MASKED_PHONE.sub("[телефон скрыт]", text)
    text = _PHONE.sub("[телефон скрыт]", text)
    text = _LONG_NUMBER.sub("[номер скрыт]", text)
    text = _URL.sub("[ссылка скрыта]", text)
    return text[:limit]


def _safe_listing(item: dict) -> dict:
    result = {}
    for key in _LISTING_FIELDS:
        value = item.get(key)
        if key == "url":
            parts = urlsplit(str(value or ""))
            result[key] = (
                value if parts.scheme in {"http", "https"} and parts.hostname else None
            )
        elif key in {
            "title",
            "snippet",
            "description",
            "city",
            "seller_type",
            "category",
            "source",
            "dimensions",
            "chemistry",
        }:
            result[key] = redact_text(
                value, limit=12000 if key == "description" else 500
            )
        else:
            result[key] = value
    flags = item.get("flags") or {}
    result["flags"] = {key: flags[key] for key in _FLAG_FIELDS if key in flags}
    result["tags"] = [
        redact_text(tag, limit=100) for tag in item.get("tags", []) if tag
    ]
    return result


def build_ai_review(
    items: list[dict], *, filters: dict | None = None, target: dict | None = None
) -> dict:
    """Return a versioned analysis bundle without seller accounts or contact fields."""
    filters = filters or {}
    safe_filters = {
        "tab": redact_text(filters.get("tab"), limit=40),
        "source": redact_text(filters.get("source"), limit=40),
        "private_only": bool(filters.get("private_only")),
        "local_only": bool(filters.get("local_only")),
        "local_city": redact_text(filters.get("local_city"), limit=100),
        "budget_max_rub": filters.get("budget_max_rub")
        if isinstance(filters.get("budget_max_rub"), (int, float))
        else None,
        "search": redact_text(filters.get("search"), limit=150),
        "sort": redact_text(filters.get("sort"), limit=40),
    }
    return {
        "schema": "ebike-hunt.ai-review.v1",
        "exported_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "target": target or {},
        "filters": safe_filters,
        "count": len(items),
        "review_instructions": REVIEW_INSTRUCTIONS,
        "privacy": "Structured seller account fields are omitted. Common phone numbers, emails, long numeric contacts, and embedded links are redacted; listing URLs remain for manual verification.",
        "listings": [_safe_listing(item) for item in items],
    }
