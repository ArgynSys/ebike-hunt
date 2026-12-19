[Русский](#ebike-hunt) | [English](#english)

# Ebike Hunt

Ebike Hunt — автономный 24/7 скринер и самообучающийся арбитраж-комбайн для поиска выгодных аккумуляторов и ячеек. Он собирает объявления, сравнивает фактическую стоимость энергии и сохраняет историю цен. При появлении капчи браузер останавливает опрос этой площадки и передаёт управление человеку через noVNC.

Поиск работает без платных LLM API: запросы хранятся и оцениваются в SQLite, а новые гипотезы строятся из описаний подходящих лотов. Результаты помогают найти кандидатов; состояние батареи, комплектацию и условия сделки нужно проверять у продавца.

## Скриншот

![Ebike Hunt: таблица лотов (демо-данные)](docs/dashboard.png)

## Схема

```text
Планировщик UCB1 → SQLite queries → Patchright / Xvfb → площадки
       ↑                    ↓               ↓              ↓
майнер запросов ← оценка лотов ← карточки и капчи ← ручная проверка noVNC
                          ↓
        SQLite WAL + FTS5 ← worker_pool → пересчёт, изображения, очередь карточек
                          ↓
                 FastAPI + тёмный PWA-скринер
```

## Стек

- Python 3.11+, FastAPI, APScheduler, SQLite с WAL и FTS5.
- Patchright Chromium под Xvfb; noVNC доступен через защищённый маршрут приложения.
- Потоковый пул фонового обслуживания: повторный скоринг, FTS5 и хеширование превью.
- HTML/CSS/JavaScript PWA без отдельной сборки фронтенда.

## Быстрый запуск на Linux

Установите Xvfb, x11vnc и noVNC средствами дистрибутива. Затем:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
patchright install chromium
cp .env.example .env
```

В `.env` задайте длинный случайный `AUTH_TOKEN`, адрес, по которому доступен сервер, и параметры поиска. Значение `PUBLIC_IP=0.0.0.0` в примере замените на имя хоста или адрес, доступный браузеру оператора. По умолчанию в примере выбрана Москва; для локальной конфигурации Новосибирска задайте `TARGET_CITY=Novosibirsk`.

Запустите приложение:

```bash
source .venv/bin/activate
python server.py
```

Откройте `http://<PUBLIC_HOST>:18765/?token=<AUTH_TOKEN>`. Автопоиск по умолчанию проходит каждые 10 минут: до трёх запросов на каждую площадку за цикл, с последовательным перебором пула запросов. Нижняя граница интервала — 10 минут; частоту запросов внутри площадок отдельно ограничивает адаптивный pacing, а капча переводит площадку в cooldown до ручной проверки. Кнопка запускает внеплановый проход.

Кнопка «Экспорт для ИИ» скачивает текущую отфильтрованную выборку в JSON вместе с конфигурацией сравнения и инструкцией для независимой проверки. Типовые телефоны, email и ссылки из описаний скрываются; структурированные данные аккаунта продавца не включаются, URL самого объявления остаётся для ручной проверки. Файл загружается в выбранную вами модель вручную: проект не отправляет данные в платные LLM API.

## VPS или домашний сервер

1. Установите Python, системные зависимости Xvfb/x11vnc/noVNC и браузерные библиотеки Patchright.
2. Скопируйте проект в `<PROJECT_DIR>`, создайте `.venv`, установите зависимости и Chromium.
3. Создайте приватный `.env`; никогда не публикуйте его. Задайте рабочие значения `TARGET_CITY`, `AUTH_TOKEN`, `PUBLIC_IP` и `NOTIFY_*`.
4. Настройте `deploy/ebike-hunt.service` и `deploy/ebike-vnc.service`: замените `<USER>` и `<PROJECT_DIR>` на значения вашей машины. Установите юниты systemd и включите их.
5. Для доступа извне используйте HTTPS reverse proxy. Не публикуйте порты VNC/noVNC напрямую: websockify слушает только loopback, а UI и WebSocket защищены токеном.

```bash
sudo systemctl enable --now ebike-vnc.service ebike-hunt.service
sudo systemctl status ebike-hunt.service
```

В `PUBLIC_IP` укажите адрес для ссылки оператора noVNC, а `NOVNC_WEB_ROOT` — каталог noVNC из пакета вашей ОС (обычно `/usr/share/novnc`). Не используйте `0.0.0.0` как публичный адрес ссылки.

## Настройка расчёта

Параметры находятся в `.env`: целевой вольтаж и серия, базовая энергия и стоимость продажи старой батареи, город, максимальная оцениваемая энергия (`MAX_TARGET_WH`), порог пошлины, доплаты за слабую BMS и отсутствие зарядного устройства, а также смета самостоятельной сборки. Образец конфигурации показывает безопасные переносимые значения. На сервере задайте свои текущие значения.

Ёмкость из диапазона вроде `25–120 Ач` оценивается по нижней границе. Такие лоты не попадают в «Топ-выгоду». В полной оценке учитываются доплаты за ЗУ, BMS слабее 60 А, пошлина зарубежного источника и пересборка донорской батареи.

## Проверки

```bash
pytest -q
python -m compileall -q .
```

## Основные API-маршруты

Все маршруты, кроме статуса авторизации, требуют токен-сессию:

- `GET /api/items` — скринер лотов.
- `GET /api/telemetry` — CPU/RAM, скорость проходов, здоровье площадок и результативные запросы.
- `GET /api/runs` — история запусков.
- `POST /api/scan` — ручной запуск.
- `POST /api/export/ai` — JSON-пакет выбранных лотов для ручного анализа моделью.
- `POST /api/hide/{id}` — скрытие объявления.

Смотрите [ARCHITECTURE.md](ARCHITECTURE.md) для схемы хранения, формул и поведения планировщика, а [CONTRIBUTING.md](CONTRIBUTING.md) — для разработки и открытого роадмапа.

---

## English

Ebike Hunt is an autonomous 24/7 screener that hunts for good deals on e-bike batteries and cells. It collects listings, compares the real cost of energy (₽ per 100 Wh, including extras such as a charger, a weak BMS and customs duty) and keeps price history. When a captcha shows up, the browser stops polling that marketplace and hands control to a human through noVNC.

It needs no paid LLM API: search queries are stored and scored in SQLite, and new query ideas are mined from descriptions of good listings. Results are candidates only; always check battery condition, what's included and the deal terms with the seller.

![Ebike Hunt: listings table (demo data)](docs/dashboard.png)

### Stack

- Python 3.11+, FastAPI, APScheduler, SQLite (WAL + FTS5).
- Patchright Chromium under Xvfb; noVNC is served through a token-protected route.
- Background worker pool: re-scoring, FTS5 and image-preview hashing.
- Dark PWA in plain HTML/CSS/JavaScript, no frontend build step.

### Quick start (Linux)

Install Xvfb, x11vnc and noVNC from your distro, then:

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
patchright install chromium
cp .env.example .env
python server.py
```

In `.env` set a long random `AUTH_TOKEN`, the address your browser reaches the server at (`PUBLIC_IP`, not `0.0.0.0`) and your search parameters (`TARGET_CITY`, voltage, series, cost estimates). Then open `http://<PUBLIC_HOST>:18765/?token=<AUTH_TOKEN>`.

Auto-scan runs every 10 minutes at most (the lower bound), up to three queries per marketplace per cycle; adaptive pacing limits request rate, and a captcha puts that marketplace on cooldown until a manual check. For a server setup use the systemd units in `deploy/` behind an HTTPS reverse proxy, and never expose VNC/noVNC ports directly.

The **AI export** button downloads the current filtered selection as JSON with the comparison config; phone numbers, emails and links from descriptions are stripped. You upload it to a model of your choice by hand, the project never sends data to LLM APIs.

### Tests

```bash
pytest -q
python -m compileall -q .
```

See [ARCHITECTURE.md](ARCHITECTURE.md) for storage, formulas and scheduler behavior, and [CONTRIBUTING.md](CONTRIBUTING.md) for development.
