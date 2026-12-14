"""Listing normalization and 20S value arbitration."""
from __future__ import annotations

import math
import re
from typing import Any

from config import (
    BASE_RESALE_RUB,
    BASE_WH,
    CUSTOMS_RATE,
    CUSTOMS_THRESHOLD_RUB,
    DIY_BMS_COST_RUB,
    DIY_CHARGER_COST_RUB,
    DIY_SUPPLIES_COST_RUB,
    DONOR_REBUILD_COST_RUB,
    MISSING_CHARGER_COST_RUB,
    TARGET_CITY,
    TARGET_VOLTAGE,
    WEAK_BMS_COST_RUB,
    WEAK_BMS_LIMIT_A,
)

OLD_BATTERY_VALUE = BASE_RESALE_RUB


def _number(pattern: str, text: str) -> float | None:
    match = re.search(pattern, text, re.I)
    return float(match.group(1).replace(",", ".")) if match else None


def parse_voltage(text: str) -> int | None:
    t = text.lower().replace("ё", "е")
    from config import TARGET_SERIES
    if re.search(rf"(?<!\d){TARGET_SERIES}\s*s(?!\w)", t):
        return TARGET_VOLTAGE
    vals = re.findall(r"(?<!\d)(36|48|60|72|84)\s*(?:v|в)(?!\w)", t, re.I)
    if str(TARGET_VOLTAGE) in vals or ("84" in vals and TARGET_VOLTAGE == 72 and not any(x in vals for x in ("36", "48", "60"))):
        return TARGET_VOLTAGE
    return int(vals[0]) if vals else None


def parse_ah(text: str) -> float | None:
    match = re.search(r"(?<![\d.])(\d+(?:[.,]\d+)?)\s*(?:a\s*\.?\s*h|ач|а\s*[·.]?\s*ч)?\s*[-–—]\s*(\d+(?:[.,]\d+)?)\s*(?:a\s*\.?\s*h|ач|а\s*[·.]?\s*ч)(?!\w)", text, re.I)
    if match:
        return float(match.group(1).replace(",", "."))
    return _number(r"(?<![\d.])(\d+(?:[.,]\d+)?)\s*(?:a\s*\.?\s*h|ач|а\s*[·.]?\s*ч)(?!\w)", text)


def parse_wh(text: str) -> float | None:
    return _number(r"(?<!\d)(\d+(?:[.,]\d+)?)\s*(?:wh|вт\s*[·.]?\s*ч|втч)(?!\w)", text)


def parse_price(value: Any, text: str = "") -> int | None:
    if isinstance(value, (int, float)) and value > 0:
        return int(value)
    match = re.search(r"(?<!\d)(\d[\d\s.,]{1,})(?:\s*)(?:₽|руб(?:\.|лей|ля)?|р\b)", text, re.I)
    digits = re.sub(r"\D", "", match.group(1)) if match else ""
    return int(digits) if digits else None


def parse_bms_current(text: str) -> int | None:
    patterns = (
        r"(?:bms|бмс)[^\d]{0,12}(\d{2,3})\s*a\b",
        r"(\d{2,3})\s*a\s*(?:bms|бмс)",
        r"(?:bms|бмс)[^\d]{0,12}(\d{2,3})\s*а\b",
        r"(\d{2,3})\s*а\s*(?:bms|бмс)",
    )
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            return int(match.group(1))
    return None


def parse_dimensions(text: str) -> str | None:
    match = re.search(r"(?<!\d)(\d{2,4})\s*[xх×*]\s*(\d{2,4})\s*[xх×*]\s*(\d{2,4})\s*(?:мм|mm)?", text, re.I)
    return "×".join(match.groups()) + " мм" if match else None


def parse_city(text: str, supplied: str | None = None) -> str | None:
    if supplied and supplied.strip():
        return supplied.strip()
    match = re.search(r"(?:город|г\.?|location)\s*[:,-]?\s*([А-ЯЁ][А-Яа-яЁё -]{2,30})", text, re.I)
    return match.group(1).strip(" .,;:-") if match else None


def normalize_listing(raw: dict[str, Any]) -> dict[str, Any]:
    title = str(raw.get("title", ""))
    snippet = str(raw.get("snippet", ""))
    description = str(raw.get("description", raw.get("text", "")))
    # Keep a clean snippet field while incorporating the card text for matching.
    full_text = " ".join(x for x in (title, snippet, description) if x).strip()
    voltage = parse_voltage(full_text)
    range_match = bool(re.search(r"(?<![\d.])\d+(?:[.,]\d+)?\s*(?:a\s*\.?\s*h|ач|а\s*[·.]?\s*ч)?\s*[-–—]\s*\d+(?:[.,]\d+)?\s*(?:a\s*\.?\s*h|ач|а\s*[·.]?\s*ч)(?!\w)", full_text, re.I))
    ah = raw.get("ah") or parse_ah(full_text)
    wh = parse_wh(full_text) or (72 * float(ah) if ah else None)
    price = parse_price(raw.get("price"), full_text)
    low = full_text.casefold()
    weak_charger = bool(re.search(r"(?:зарядк\w*|зу|charger)[^.;,]{0,20}2\s*a|2\s*a[^.;,]{0,20}(?:зарядк\w*|зу|charger)", low))
    has_charger = bool(re.search(r"зарядк\w*|\bзу\b|charger|84\s*v\s*(?:5|10)\s*a|84\s*в\s*(?:5|10)\s*а", low))
    bms_a = parse_bms_current(full_text)
    chemistry = "LiFePO4" if re.search(r"li[\s-]*fe[\s-]*po4|лифер|лфп|3[.,]2\s*(?:v|в)", low) else (
        "NMC" if re.search(r"\bnmc\b|li[\s-]*ion|литий[- ]?ион", low) else None)
    is_cells = bool(re.search(r"ячейк|призм|21700|элемент\w*", low))
    flags = {
        "weak_charger": weak_charger, "has_charger": has_charger,
        "is_lifepo4": bool(re.search(r"li[\s-]*fe[\s-]*po4|лифер|лфп|3[.,]2\s*v|3[.,]2\s*в", low)),
        "used": bool(re.search(r"\bб\s*/?\s*у\b|\bused\b|с пробегом|после эксплуатации", low)),
        "is_range": range_match, "customs_duty": 0,
        "weak_bms": bms_a is not None and bms_a < WEAK_BMS_LIMIT_A,
        "bms_a": bms_a,
        "cell_brands": sorted(set(re.findall(r"CATL|EVE|Lishen|SK|Samsung|LG|JK\s*BMS|JBD|21700|призмы|пакеты", full_text, re.I))),
        "urgent": bool(re.search(r"срочно|торг|скину|разбор|не пригодился", low)),
    }
    accessory = bool(re.search(r"разъем|корпус|наклейк|сумк|гол(?:ая|ый)\s*bms|bms\s+без\s+банок", low)) and not is_cells
    return {**raw, "title": title, "snippet": snippet, "description": description, "full_text": full_text,
            "price": price, "voltage": voltage, "ah": float(ah) if ah is not None else None,
            "wh": float(wh) if wh is not None else None, "flags": flags, "is_cells": is_cells,
            "is_accessory": accessory, "has_charger": has_charger, "bms_a": bms_a,
            "chemistry": chemistry, "dimensions": parse_dimensions(full_text),
            "city": parse_city(full_text, raw.get("city")),
            "delivery_available": bool(re.search(r"доставк\w*|отправлю|сдэк|почта россии", low))}


def _category(item: dict[str, Any], text: str) -> str:
    category = item.get("category")
    if category in {"ready_72v", "diy_cells", "donor"}:
        return category
    if item.get("is_cells") or re.search(r"призм|ячейк|21700|элемент", text):
        return "diy_cells"
    if re.search(r"неисправ|донор|перепаков|60\s*v\s*(?:50|60)\s*ah|48\s*v\s*60\s*ah", text):
        return "donor"
    return "ready_72v"


def evaluate_listing(raw: dict[str, Any], *, known_price: int | None = None) -> dict[str, Any]:
    item = normalize_listing(raw)
    price, ah, wh, voltage = item["price"], item["ah"], item["wh"], item["voltage"]
    text = item["full_text"].casefold()
    category = _category(item, text)
    reasons: list[str] = []
    multi = bool(re.search(r"мультивольт|multi.?voltage|36\s*[/,|]\s*48|48\s*[/,|]\s*60", text))
    if category == "ready_72v" and voltage not in (None, TARGET_VOLTAGE) and not multi:
        reasons.append("unsupported_voltage")
    if re.search(r"свинц|\bagm\b|гелев|\bsla\b", text):
        reasons.append("lead_battery")
    if re.search(r"спам|продвижение объявления", text):
        reasons.append("spam")
    if item["is_accessory"]:
        reasons.append("accessory")

    effective_price = price
    tags: list[str] = []
    if category == "ready_72v" and price is not None:
        if not item["has_charger"] or item["flags"]["weak_charger"]:
            effective_price = price + MISSING_CHARGER_COST_RUB
            tags.append(f"+{MISSING_CHARGER_COST_RUB // 1000}к ЗУ")
        if item["flags"]["weak_bms"]:
            effective_price += WEAK_BMS_COST_RUB
            tags.append(f"+{WEAK_BMS_COST_RUB // 1000}к BMS")
    if item.get("source") == "ali" and price is not None and price > CUSTOMS_THRESHOLD_RUB:
        duty = round((price - CUSTOMS_THRESHOLD_RUB) * CUSTOMS_RATE)
        effective_price = (effective_price if effective_price is not None else price) + duty
        item["flags"]["customs_duty"] = duty
        tags.append("+пошлина")

    build_price = None
    if category == "diy_cells" and price is not None:
        # If listing explicitly offers a lot, buy enough lots to reach 20 cells;
        # otherwise assume the stated price is per cell.
        count_match = re.search(r"(?<!\d)(\d+)\s*(?:шт|штук|элемент\w*|ячеек)", text)
        count = int(count_match.group(1)) if count_match else 1
        price_for_20 = price * math.ceil(20 / count)
        build_price = price_for_20 + DIY_BMS_COST_RUB + DIY_CHARGER_COST_RUB + DIY_SUPPLIES_COST_RUB
        effective_price = build_price
        if ah and not parse_wh(item["full_text"]):
            wh = (64 if item["flags"]["is_lifepo4"] else 72) * float(ah)
        if wh is None:
            # Cell capacity is often stated without the resulting pack energy.
            cell_ah = ah
            if cell_ah:
                wh = (64 if item["flags"]["is_lifepo4"] else 72) * float(cell_ah)
        tags.append("20S самосбор")

    if category == "donor" and price is not None:
        effective_price = price + DONOR_REBUILD_COST_RUB
        tags.append("ДОНОР 20S")

    if item["flags"]["is_range"]:
        tags.append("диапазон Ач")
    if item["flags"]["urgent"]:
        tags.append("СРОЧНО")
    if item["flags"]["weak_bms"]:
        tags.append(f"BMS {item['bms_a']}A")
    if item["flags"]["cell_brands"]:
        tags.extend(item["flags"]["cell_brands"])

    rub_per_100wh = (effective_price / wh * 100) if effective_price is not None and wh else None
    if category == "diy_cells" and (rub_per_100wh is None or rub_per_100wh > 1450):
        reasons.append("diy_over_price_limit")
    if category == "donor" and (wh is None or wh < 2500 or rub_per_100wh is None or rub_per_100wh > 950):
        reasons.append("donor_over_price_limit")
    if category == "ready_72v" and item["flags"]["is_lifepo4"] and rub_per_100wh is not None and rub_per_100wh > 1600:
        reasons.append("lifepo4_over_price_limit")

    drop_pct = round((known_price - price) / known_price * 100) if known_price and price is not None and price < known_price else 0
    dropped = drop_pct >= 15
    # Keep sellers' broad ranges visible, but never award them the top-value flag.
    ready_cheap = bool(category == "ready_72v" and voltage == 72 and price is not None and price < 26000)
    is_imba = bool(not reasons and not item["flags"]["is_range"] and wh is not None and wh >= 2500 and
                   ((rub_per_100wh is not None and rub_per_100wh <= 1350) or ready_cheap or dropped))
    shortlist = not reasons and (category == "donor" or category == "diy_cells" or
                                 bool((wh and wh >= 1800 and rub_per_100wh is not None and rub_per_100wh <= 1750) or ready_cheap))
    item.update({"category": category, "build_price": build_price,
                 "wh": wh,
                 "effective_price": round(effective_price) if effective_price is not None else None,
                 "rub_per_100wh": round(rub_per_100wh, 2) if rub_per_100wh is not None else None,
                 "gain_pct": round(((wh - BASE_WH) / BASE_WH) * 100) if wh is not None else None,
                 "net_upgrade_cost": round(effective_price - BASE_RESALE_RUB) if effective_price is not None else None,
                 "drop_pct": drop_pct, "tags": tags, "shortlist": shortlist, "is_imba": is_imba,
                 "rejected_reasons": reasons, "price_dropped": dropped})
    return item
