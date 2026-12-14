"""Persistent, visible browser scraping with a human-operated captcha pause."""
import asyncio
import os
import random
import re
import time
from urllib.parse import quote_plus

from config import (
    AUTH_TOKEN,
    BROWSER_PROFILE,
    PORT,
    PUBLIC_IP,
    SEARCH_DELAY_MAX,
    SEARCH_DELAY_MIN,
)
from notifier import send_push
from pacing import AdaptivePacer
from parsers.wb import parse_payload

CAPTCHA_TEXT = ("подтвердите, что вы не робот", "проверка безопасности", "captcha", "unusual traffic",
                "доступ ограничен", "проблема с ip", "страница не загрузилась из-за проблем с ip",
                "пройти проверку", "подозрительная активность", "пройдите проверку", "slide to verify")
SOURCE_HEALTH = {}
PACERS = {}


def _city_slug(value: str) -> str:
    table = str.maketrans({"а":"a","б":"b","в":"v","г":"g","д":"d","е":"e","ё":"e",
        "ж":"zh","з":"z","и":"i","й":"y","к":"k","л":"l","м":"m","н":"n","о":"o",
        "п":"p","р":"r","с":"s","т":"t","у":"u","ф":"f","х":"kh","ц":"ts","ч":"ch",
        "ш":"sh","щ":"shch","ъ":"","ы":"y","ь":"","э":"e","ю":"yu","я":"ya"})
    return re.sub(r"[^a-z0-9]+", "-", value.lower().translate(table)).strip("-")


def search_url(source: str, query_spec: dict) -> str:
    query = query_spec.get("query_text") or query_spec.get("query") or ""
    region, mode = query_spec.get("region", "country"), query_spec.get("sort_mode", "newest")
    if source == "wb":
        return "https://www.wildberries.ru/catalog/0/search.aspx?search=" + quote_plus(query)
    if source == "avito":
        path = _city_slug(region) if region not in {"country", "россия", "all"} else "rossiya"
        params = ["q=" + quote_plus(query), "s=104"]
        if mode == "private":
            params.append("user=1")
        return "https://www.avito.ru/" + path + "?" + "&".join(params)
    if source == "ozon":
        return "https://www.ozon.ru/search/?text=" + quote_plus(query)
    if source == "ali":
        return "https://aliexpress.ru/wholesale?SearchText=" + quote_plus(query)
    raise ValueError(f"Unsupported marketplace: {source}")

async def _captcha_visible(page):
    try:
        text = (await page.locator("body").inner_text(timeout=3000)).casefold()
        if any(marker in text for marker in CAPTCHA_TEXT):
            return True
        selectors = page.locator('iframe[src*="captcha"], [class*="captcha"], [id*="captcha"], [class*="antibot"]')
        for index in range(await selectors.count()):
            if await selectors.nth(index).is_visible():
                return True
        return False
    except Exception:
        return False

async def _wait_for_human(page, source):
    link = f"http://{PUBLIC_IP}:{PORT}/captcha?token={AUTH_TOKEN}"
    try:
        send_push(f"Нужно пройти капчу на {source}", f"Откройте noVNC и пройдите проверку. Ожидание до 10 минут. {link}", link, "high")
    except Exception as exc:
        print(f"Captcha push failed: {exc}")
    for _ in range(200):
        await asyncio.sleep(3)
        if not await _captcha_visible(page):
            await page.context.storage_state(path=f"{BROWSER_PROFILE}/storage_state.json")
            return True
    return False

async def fetch(source, queries, detail_jobs=None, on_progress=None):
    os.environ.pop("WAYLAND_DISPLAY", None)
    os.environ.pop("XDG_SESSION_TYPE", None)
    os.environ["DISPLAY"] = os.getenv("VNC_DISPLAY", ":99")
    try:
        from patchright.async_api import async_playwright
    except ImportError as exc:
        raise RuntimeError("Install browser support with: pip install patchright && patchright install chromium") from exc
    os.makedirs(BROWSER_PROFILE, exist_ok=True)
    output = []
    detail_jobs = detail_jobs or []
    pacer = PACERS.setdefault(source, AdaptivePacer(SEARCH_DELAY_MIN, SEARCH_DELAY_MAX))
    SOURCE_HEALTH[source] = {"status": "scanning", "cooldown_until": None, "last_latency": None}
    async with async_playwright() as p:
        browser = await p.chromium.launch_persistent_context(
            BROWSER_PROFILE, headless=False,
            args=["--disable-blink-features=AutomationControlled", "--ozone-platform=x11"],
        )
        page = browser.pages[0] if browser.pages else await browser.new_page()
        for job in detail_jobs:
            try:
                await page.goto(job["url"], wait_until="domcontentloaded", timeout=45000)
                description = await page.locator("body").evaluate("""body => {
                  const selectors = [
                    '[data-marker="item-view/item-description"]', '[data-marker="item-view/item-params"]',
                    '[data-marker="item-view/title-info"]', '[data-widget="webProductHeading"]',
                    '[data-widget="webCharacteristics"]', '[data-widget="webDescription"]',
                    '[data-widget="webPrice"]'
                  ];
                  const parts = [];
                  const seen = new Set();
                  for (const selector of selectors) {
                    for (const node of document.querySelectorAll(selector)) {
                      const text = (node.innerText || '').replace(/\\s+/g, ' ').trim();
                      if (text && !seen.has(text)) { parts.push(text); seen.add(text); }
                    }
                  }
                  if (parts.length) return parts.join('\\n').slice(0, 12000);
                  const main = document.querySelector('main') || body;
                  return (main.innerText || '').slice(0, 12000);
                }""")
                output.append({"_detail_item_id": job["item_id"], "_detail_description": description[:12000]})
            except Exception as exc:
                output.append({"_detail_item_id": job["item_id"], "_detail_error": str(exc)[:300]})
        for query_spec in queries:
            if pacer.cooling_down:
                SOURCE_HEALTH[source].update({"status": "cooldown", "cooldown_until": pacer.cooldown_until})
                break
            if isinstance(query_spec, dict):
                query = query_spec.get("query_text") or query_spec.get("query", "")
                category = query_spec.get("category", "ready_72v")
                query_id = query_spec.get("id")
            else:
                query, category, query_id = query_spec, "ready_72v", None
            if on_progress:
                on_progress(source, query)
            wb_response_tasks = []
            query_started = time.monotonic()
            def on_response(response):
                if source == "wb" and "search.wb.ru" in response.url:
                    async def read_payload():
                        try:
                            payload = await response.json()
                            for product in parse_payload(payload):
                                product.update({"query_text": query, "query_id": query_id,
                                                "region": query_spec.get("region", "country") if isinstance(query_spec, dict) else "country",
                                                "category": category})
                                output.append(product)
                        except Exception:
                            pass
                    wb_response_tasks.append(asyncio.create_task(read_payload()))
            if source == "wb":
                page.on("response", on_response)
            try:
                await page.goto(search_url(source, query_spec if isinstance(query_spec, dict) else {"query": query}),
                                wait_until="domcontentloaded", timeout=60000)
            except Exception:
                pacer.observe(time.monotonic() - query_started, failed=True)
                SOURCE_HEALTH[source].update({"status": "slow_or_unavailable", "last_latency": time.monotonic() - query_started})
                continue
            if source == "wb":
                await asyncio.sleep(2)
                page.remove_listener("response", on_response)
                if wb_response_tasks:
                    await asyncio.gather(*wb_response_tasks, return_exceptions=True)
            captcha_seen = await _captcha_visible(page)
            if captcha_seen and not await _wait_for_human(page, source):
                pacer.observe(time.monotonic() - query_started, captcha=True)
                SOURCE_HEALTH[source].update({"status": "captcha_cooldown", "cooldown_until": pacer.cooldown_until})
                break
            latency = time.monotonic() - query_started
            pacer.observe(latency, captcha=captcha_seen)
            SOURCE_HEALTH[source].update({"status": "captcha_cleared" if captcha_seen else "healthy",
                                          "last_latency": round(latency, 2),
                                          "cooldown_until": pacer.cooldown_until if captcha_seen else None})
            await asyncio.sleep(pacer.delay)
            for _ in range(2):
                await page.mouse.wheel(0, random.randint(500, 900))
                await asyncio.sleep(random.uniform(0.5, 1.0))
            cards = await page.locator("a[href]").evaluate_all("""els => els.map(a => {
              const clean = s => (s || '').replace(/\\s+/g, ' ').trim();
              const links = node => node ? node.querySelectorAll('a[href]').length : 999;
              const textOf = node => clean(node?.innerText || '');
              const bounded = node => {
                const text = textOf(node);
                return text.length >= 25 && text.length <= 1200 && links(node) <= 4;
              };
              let root = a.closest('[data-product-id], [class*="product-card"], [class*="ProductCard"], article, li');
              if (!bounded(root)) {
                root = null;
                let node = a;
                for (let depth = 0; node && depth < 8; depth++, node = node.parentElement) {
                  if (bounded(node)) { root = node; break; }
                }
              }
              root = root || a;
              const text = textOf(root);
              const generic = /^(?:новинка|распродажа|вау-цены|скидка|цена что надо|популярное|акция)$/i;
              const usable = s => s && s.length > 8 && s.length <= 220 &&
                !/(?:₽|руб|с купоном|купон)/i.test(s) && !generic.test(s);
              const titleNodes = [...root.querySelectorAll('h3, h2, [class*="title"], [data-pl*="title"]')];
              let title = titleNodes.map(n => clean(n.innerText || n.getAttribute('title'))).find(usable) || '';
              if (!title) title = (a.innerText || '').split('\\n').map(clean).find(usable) || '';
              if (!title) title = clean(a.getAttribute('title'));
              const img = root.querySelector('img') || a.querySelector('img');
              const image_url = img ? (img.currentSrc || img.getAttribute('src') || img.getAttribute('data-src') || img.getAttribute('data-lazy-src') || (img.getAttribute('srcset') || '').split(',')[0].trim().split(' ')[0]) : '';
              const descNode = root.querySelector('[class*="description"], [class*="Description"], [data-marker*="item-specific"]');
              const snippet = clean(descNode?.innerText || '').slice(0, 500);
              const sellerText = clean(root.querySelector('[class*="seller"], [class*="Seller"], [data-marker*="seller"]')?.innerText || '');
              let seller_type = null;
              if (/(частн|частное лицо|частный продавец)/i.test(sellerText)) seller_type = 'private';
              else if (/(магазин|компан|юрлицо|официальный продавец)/i.test(sellerText)) seller_type = 'shop';
              const pm = text.match(/(?:^|\\n)\\s*([0-9][0-9\\s.,]*)\\s*(?:₽|руб(?:\\.|лей|ля)?|р\\b)/i);
              const price = pm ? Number(pm[1].replace(/[^0-9]/g,'')) : null;
              return {href:a.href, title, snippet, seller_type, price, image_url, text, link_count:links(root)};
            }).filter(x => x.title && x.text.length >= 25 && x.text.length <= 1200 && x.link_count <= 4 && x.href)""")
            unique = set()
            for card in cards:
                url = card["href"].split("#")[0]
                if url in unique or not any(host in url for host in ("wildberries.ru", "avito.ru", "ozon.ru", "aliexpress.ru")):
                    continue
                unique.add(url)
                title = (card.get("title") or "").strip()
                if not title:
                    continue
                existing = next((item for item in reversed(output) if item.get("url", "").split("?")[0] == url.split("?")[0]), None) if source == "wb" else None
                if existing:
                    existing["image_url"] = card.get("image_url") or existing.get("image_url")
                    continue
                output.append({"source": source, "category": category, "url": url, "title": title,
                               "snippet": card.get("snippet") or "", "seller_type": card.get("seller_type"),
                               "price": card.get("price"), "description": card["text"], "text": card["text"],
                               "image_url": card.get("image_url") or None, "query_text": query,
                               "query_id": query_id,
                               "region": query_spec.get("region", "country") if isinstance(query_spec, dict) else "country"})
        await browser.close()
    return output
