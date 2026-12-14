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
    MAX_TARGET_WH,
    MISSING_CHARGER_COST_RUB,
    TARGET_VOLTAGE,
    WEAK_BMS_COST_RUB,
    WEAK_BMS_LIMIT_A,
)

OLD_BATTERY_VALUE = BASE_RESALE_RUB


def _number(pattern: str, text: str) -> float | None:
    match = re.search(pattern, text, re.IGNORECASE)
    return float(match.group(1).replace(",", ".")) if match else None


def parse_voltage(text: str) -> int | None:
    t = text.lower().replace("ё", "е")
    from config import TARGET_SERIES
    if re.search(rf"(?<!\d){TARGET_SERIES}\s*s(?!\w)", t):
        return TARGET_VOLTAGE
    if re.search(r"(?<![\d.])3[.,](?:2|6|65|7)\s*(?:v|в)(?!\w)", t):
        return 3
    vals = [float(value.replace(",", ".")) for value in re.findall(
        r"(?<!\d)(12[.,]8|12|24|25[.,]6|36|48|52|60|64|67[.,]2|72|74|84|86|96)\s*(?:v|в)(?!\w)", t, re.IGNORECASE)]
    if TARGET_VOLTAGE in vals or (TARGET_VOLTAGE == 72 and (74 in vals or 84 in vals)):
        return TARGET_VOLTAGE
    if TARGET_VOLTAGE == 72 and 64 in vals and re.search(r"lif?e?po4|лифер|лфп|\b20\s*s\b", t, re.IGNORECASE):
        return TARGET_VOLTAGE
    return int(vals[0]) if vals else None


def parse_ah(text: str) -> float | None:
    # Convert explicit milliamp-hours before looking for Ah. The upper bound
    # prevents listings such as "640000 ah" from turning into enormous deals.
    mah = re.search(r"(?<![\d.])(\d[\d\s\u00a0]*(?:[.,]\d+)?)\s*(?:m\s*a\s*h|ма\s*ч)(?!\w)", text, re.IGNORECASE)
    if mah:
        number = re.sub(r"[\s\u00a0]", "", mah.group(1))
        if re.fullmatch(r"\d{1,3},\d{3}", number):
            number = number.replace(",", "")
        value = float(number.replace(",", ".")) / 1000
        return value if 0.1 <= value <= 1000 else None
    unit = r"(?:a\s*\.?\s*h|ач|а\s*[·.]?\s*ч)"
    slash = re.search(
        rf"(?<![\d.])(\d+(?:[.,]\d+)?(?:\s*[/|]\s*\d+(?:[.,]\d+)?)+)\s*{unit}(?!\w)",
        text,
        re.IGNORECASE,
    )
    if slash:
        vals = [
            float(part.replace(",", "."))
            for part in re.split(r"\s*[/|]\s*", slash.group(1))
        ]
        valid = [v for v in vals if 0.1 <= v <= 1000]
        return min(valid) if valid else None
    match = re.search(rf"(?<![\d.])(\d+(?:[.,]\d+)?)\s*{unit}?\s*[-–—]\s*(\d+(?:[.,]\d+)?)\s*{unit}(?!\w)", text, re.IGNORECASE)
    if match:
        low_v = float(match.group(1).replace(",", "."))
        high_v = float(match.group(2).replace(",", "."))
        value = min(low_v, high_v)
        return value if 0.1 <= value <= 1000 else None
    all_ah = [
        float(m.replace(",", "."))
        for m in re.findall(rf"(?<![\d.])(\d+(?:[.,]\d+)?)\s*{unit}(?!\w)", text, re.IGNORECASE)
    ]
    valid = [v for v in all_ah if 0.1 <= v <= 1000]
    if not valid:
        return None
    return min(valid) if len(set(valid)) > 1 else valid[0]


def parse_wh(text: str) -> float | None:
    value = _number(r"(?<!\d)(\d+(?:[.,]\d+)?)\s*(?:wh|вт\s*[·.]?\s*ч|втч)(?!\w)", text)
    return value if value is not None and 0 < value <= 100_000 else None


def parse_price(value: Any, text: str = "") -> int | None:
    if isinstance(value, (int, float)) and value > 0:
        return int(value)
    match = re.search(r"(?<!\d)(\d[\d\s.,]{1,})(?:\s*)(?:₽|руб(?:\.|лей|ля)?|р\b)", text, re.IGNORECASE)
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
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return int(match.group(1))
    return None


def parse_dimensions(text: str) -> str | None:
    match = re.search(r"(?<!\d)(\d{2,4})\s*[xх×*]\s*(\d{2,4})\s*[xх×*]\s*(\d{2,4})\s*(?:мм|mm)?", text, re.IGNORECASE)
    return "×".join(match.groups()) + " мм" if match else None


def parse_city(text: str, supplied: str | None = None) -> str | None:
    if supplied and supplied.strip():
        return supplied.strip()
    match = re.search(r"(?:город|г\.?|location)\s*[:,-]?\s*([А-ЯЁ][А-Яа-яЁё -]{2,30})", text, re.IGNORECASE)
    return match.group(1).strip(" .,;:-") if match else None


def normalize_listing(raw: dict[str, Any]) -> dict[str, Any]:
    title = str(raw.get("title", ""))
    snippet = str(raw.get("snippet", ""))
    description = str(raw.get("description", raw.get("text", "")))
    # Keep a clean snippet field while incorporating the card text for matching.
    full_text = " ".join(x for x in (title, snippet, description) if x).strip()
    voltage = next((value for part in (title, snippet, description)
                    if (value := parse_voltage(part)) is not None), None)
    unit_re = r"(?:a\s*\.?\s*h|ач|а\s*[·.]?\s*ч)"
    title_ah_vals = {
        float(m.replace(",", "."))
        for m in re.findall(rf"(?<![\d.])(\d+(?:[.,]\d+)?)\s*{unit_re}(?!\w)", title, re.IGNORECASE)
    }
    range_match = bool(
        re.search(rf"(?<![\d.])\d+(?:[.,]\d+)?\s*{unit_re}?\s*[-–—]\s*\d+(?:[.,]\d+)?\s*{unit_re}(?!\w)", full_text, re.IGNORECASE)
        or re.search(rf"(?<![\d.])\d+(?:[.,]\d+)?(?:\s*[/|]\s*\d+(?:[.,]\d+)?)+\s*{unit_re}(?!\w)", full_text, re.IGNORECASE)
        or len({v for v in title_ah_vals if 0.1 <= v <= 1000}) >= 2
    )
    supplied_ah = raw.get("ah")
    try:
        supplied_ah = float(supplied_ah) if supplied_ah is not None else None
    except (TypeError, ValueError):
        supplied_ah = None
    ah = supplied_ah if supplied_ah is not None and 0.1 <= supplied_ah <= 1000 else next(
        (value for part in (title, snippet, description)
         if (value := parse_ah(part)) is not None), None)
    wh = next((value for part in (title, snippet, description)
               if (value := parse_wh(part)) is not None), None)
    price = parse_price(raw.get("price"), full_text)
    low = full_text.casefold()
    weak_charger = bool(re.search(r"(?:зарядк\w*|зу|charger)[^.;,]{0,20}2\s*a|2\s*a[^.;,]{0,20}(?:зарядк\w*|зу|charger)", low))
    has_charger = bool(re.search(r"зарядк\w*|\bзу\b|charger|84\s*v\s*(?:5|10)\s*a|84\s*в\s*(?:5|10)\s*а", low))
    bms_a = parse_bms_current(full_text)
    chemistry = "LiFePO4" if re.search(r"li[\s-]*fe[\s-]*po4|лифер|лфп|3[.,]2\s*(?:v|в)", low) else (
        "NMC" if re.search(r"\bnmc\b|li[\s-]*ion|литий[- ]?ион", low) else None)
    if wh is None and ah is not None:
        nominal_voltage = 64 if chemistry == "LiFePO4" and TARGET_VOLTAGE == 72 else (voltage or TARGET_VOLTAGE)
        wh = nominal_voltage * float(ah)
    title_low = title.casefold().replace("ё", "е")
    pack_voltage_in_title = bool(re.search(r"(?<!\d)(?:12|24|36|48|52|60|64|72|74|84|96)\s*(?:v|в)(?!\w)", title_low))
    explicit_cell_word = bool(re.search(r"ячейк|элемент\w*|призм|\bcells?\b|\blf\d{2,3}\b", title_low))
    single_cell_voltage = bool(re.search(r"(?<![\d.])3[.,](?:2|6|65|7)\s*(?:v|в)(?!\w)", title_low))
    cell_form_factor = bool(re.search(r"\b(?:18650|21700|32700|60145)\b", title_low))
    cell_marker = explicit_cell_word or single_cell_voltage or (cell_form_factor and not pack_voltage_in_title)
    cell_spec = bool(re.search(r"lif?e?po4|\blfp\b|лифер|лфп|\bnmc\b|\bncm\b|catl|\beve\b|lishen|samsung|\blg\b|\d+(?:[.,]\d+)?\s*(?:ah|ач|а\s*[·.]?\s*ч)|3[.,](?:2|6|65|7)\s*(?:v|в)|\b\d{4,5}\s*mah", title_low))
    is_cells = cell_marker and cell_spec
    flags = {
        "weak_charger": weak_charger, "has_charger": has_charger,
        "is_lifepo4": bool(re.search(r"li[\s-]*fe[\s-]*po4|лифер|лфп|3[.,]2\s*v|3[.,]2\s*в", low)),
        "used": bool(re.search(r"\bб\s*/?\s*у\b|\bused\b|с пробегом|после эксплуатации", low)),
        "is_range": range_match, "customs_duty": 0,
        "weak_bms": bms_a is not None and bms_a < WEAK_BMS_LIMIT_A,
        "bms_a": bms_a,
        "cell_brands": sorted(set(re.findall(r"CATL|EVE|Lishen|SK|Samsung|LG|JK\s*BMS|JBD|21700|призмы|пакеты", full_text, re.IGNORECASE))),
        "urgent": bool(re.search(r"срочно|торг|скину|разбор|не пригодился", low)),
    }
    charger_title = bool(
        re.search(r"(?:^|/\s*)(?:умн\w+\s+)?зарядн\w*(?:\s+устройств\w*)?\b", title_low)
        or re.search(r"зарядн\w*(?:\s+устройств\w*)?\s+для\s+(?:акб|аккумулятор|батаре|электровел|электроскут)", title_low)
        or re.search(r"(?:^|/\s*)(?:bms|бмс|балансир)\b", title_low)
    )
    accessory = (bool(re.search(r"разъем|корпус|наклейк|сумк|гол(?:ая|ый)\s*bms|bms\s+без\s+банок", low)) or charger_title) and not is_cells
    return {**raw, "title": title, "snippet": snippet, "description": description, "full_text": full_text,
            "price": price, "voltage": voltage, "ah": float(ah) if ah is not None else None,
            "wh": float(wh) if wh is not None else None, "flags": flags, "is_cells": is_cells,
            "is_accessory": accessory, "has_charger": has_charger, "bms_a": bms_a,
            "chemistry": chemistry, "dimensions": parse_dimensions(full_text),
            "city": parse_city(full_text, raw.get("city")),
            "delivery_available": bool(re.search(r"доставк\w*|отправлю|сдэк|почта россии", low))}


def _category(item: dict[str, Any], text: str) -> str | None:
    """Classify from the product title and evidence, never from the search query alone."""
    title = item["title"].casefold().replace("ё", "е")
    title = re.sub(r"\s+", " ", title)
    if re.search(r"светильник|светодиод|футболк|опыт\w* для детей|аренд\w*|прокат\w*|услуг\w*|ремонт\w*|\bремон\b|на заказ|изготовлени\w*", title):
        return None
    if item.get("is_cells"):
        return "diy_cells"

    battery_title = bool(re.search(r"\bакб\b|аккум\w*|батаре\w*|\bbatter(?:y|ies)\b", title))
    donor_words = bool(re.search(r"неисправ|под восстановлен|донор|на разбор|перепаков|разбор аккумулятор", text))
    traction = bool(re.search(r"электровел|электроскут|электромото|тягов|\b20\s*s\b|(?:48|60|72|84)\s*(?:v|в)", text))
    if battery_title and donor_words and traction:
        return "donor"
    if battery_title:
        return "ready_72v"
    # The query's category is not evidence that the listing itself is a battery.
    return None


def evaluate_listing(raw: dict[str, Any], *, known_price: int | None = None) -> dict[str, Any]:
    item = normalize_listing(raw)
    price, ah, wh, voltage = item["price"], item["ah"], item["wh"], item["voltage"]
    text = item["full_text"].casefold()
    category = _category(item, text)
    reasons: list[str] = []
    if category is None:
        category = "ready_72v"
        reasons.append("not_battery_listing")
    elif category == "donor" and ah is not None:
        explicit_wh = any(parse_wh(part) is not None
                          for part in (item["title"], item["snippet"], item["description"]))
        if not explicit_wh:
            nominal_voltage = 64 if item["flags"]["is_lifepo4"] and TARGET_VOLTAGE == 72 else TARGET_VOLTAGE
            wh = nominal_voltage * float(ah)
            item["wh"] = wh
    multi = bool(re.search(r"мультивольт|multi.?voltage|36\s*[/,|]\s*48|48\s*[/,|]\s*60", text))
    if category == "ready_72v" and voltage not in (None, TARGET_VOLTAGE) and not multi:
        reasons.append("unsupported_voltage")
    if category == "ready_72v" and voltage is None:
        reasons.append("voltage_unknown")
    if wh is None or wh < 1800 or wh > MAX_TARGET_WH:
        reasons.append("capacity_unknown_or_too_small")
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
        # Read lot size from title/snippet to avoid matching unrelated packaging counts in descriptions.
        lot_text = f"{item['title']} {item['snippet']}".casefold()
        count_match = re.search(r"(?<!\d)(\d+)\s*(?:шт\.?|штук|элемент\w*|ячеек)", lot_text)
        count = int(count_match.group(1)) if count_match else 1
        one_cell = r"(?:одн(?:у|ой)|1)"
        per_cell = bool(re.search(rf"(?:цена|стоимость)(?:\s+указана)?\s+(?:за\s+)?{one_cell}\s*(?:ячейк|элемент)|за\s+{one_cell}\s*ячейк", text))
        unit_price = re.search(rf"(?<!\d)(\d[\d\s\u00a0]{{2,}})(?:\s*(?:₽|руб(?:\.|лей|ля)?))?\s*(?:цена|стоимость)?\s*(?:за\s+)?{one_cell}\s*(?:ячейк|элемент)", text)
        unit_price_value = int(re.sub(r"\D", "", unit_price.group(1))) if unit_price else price
        if count > 1 and ah and ah >= 10 and (price / count) < 400:
            per_cell = True
        price_for_20 = unit_price_value * 20 if per_cell else price * math.ceil(20 / max(1, count))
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
    ready_cheap = bool(category == "ready_72v" and voltage == TARGET_VOLTAGE and wh is not None and
                        wh >= 1800 and price is not None and price < 26000)
    is_imba = bool(not reasons and not item["flags"]["is_range"] and wh is not None and wh >= 2500 and
                   ((rub_per_100wh is not None and rub_per_100wh <= 1350) or ready_cheap or dropped))
    shortlist = not reasons and price is not None and (category == "donor" or category == "diy_cells" or
                                 bool((wh and wh >= 1800 and rub_per_100wh is not None and rub_per_100wh <= 1750) or ready_cheap))
    has_explicit_wh = any(parse_wh(part) is not None
                          for part in (item["title"], item["snippet"], item["description"]))
    detail_candidate = bool(
        not shortlist and item.get("seller_type") == "private" and price is not None and
        (ah is None or voltage is None) and not has_explicit_wh and
        category in {"ready_72v", "diy_cells", "donor"} and
        all(reason in {"capacity_unknown_or_too_small", "voltage_unknown"} for reason in reasons)
    )
    item.update({"category": category, "build_price": build_price,
                 "wh": wh,
                 "effective_price": round(effective_price) if effective_price is not None else None,
                 "rub_per_100wh": round(rub_per_100wh, 2) if rub_per_100wh is not None else None,
                 "gain_pct": round(((wh - BASE_WH) / BASE_WH) * 100) if wh is not None else None,
                 "net_upgrade_cost": round(effective_price - BASE_RESALE_RUB) if effective_price is not None else None,
                 "drop_pct": drop_pct, "tags": tags, "shortlist": shortlist, "is_imba": is_imba,
                 "rejected_reasons": reasons, "price_dropped": dropped, "needs_detail": detail_candidate})
    return item
