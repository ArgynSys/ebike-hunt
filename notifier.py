"""Small universal push adapter for ntfy, Gotify, or JSON webhook."""
import argparse
import requests

from config import NOTIFY_TOKEN, NOTIFY_TYPE, NOTIFY_URL

def send_push(title: str, message: str, click_url: str | None = None, priority: str = "default"):
    kind = (NOTIFY_TYPE or "none").strip().lower()
    if kind == "none" or not NOTIFY_URL or "example.com" in NOTIFY_URL.casefold():
        return True
    headers = {}
    if NOTIFY_TOKEN:
        headers["Authorization"] = f"Bearer {NOTIFY_TOKEN}"
    if kind == "ntfy":
        headers.update({"Title": title, "Priority": str(priority)})
        if click_url:
            headers["Click"] = click_url
        response = requests.post(NOTIFY_URL, data=message.encode(), headers=headers, timeout=15)
    elif kind == "gotify":
        url = NOTIFY_URL.rstrip("/") + "/message"
        params = {"token": NOTIFY_TOKEN} if NOTIFY_TOKEN else {}
        numeric_priority = {"min": 1, "low": 2, "default": 5, "high": 8, "urgent": 10}.get(str(priority), 5)
        body = {"title": title, "message": message, "priority": numeric_priority,
                "extras": {"client::notification": {"click": {"url": click_url}}} if click_url else {}}
        response = requests.post(url, params=params, json=body, headers=headers, timeout=15)
    elif kind == "webhook":
        response = requests.post(NOTIFY_URL, json={"title": title, "message": message,
                                     "click_url": click_url, "priority": priority}, headers=headers, timeout=15)
    else:
        raise ValueError(f"Unsupported NOTIFY_TYPE: {kind}")
    response.raise_for_status()
    return response

if __name__ == "__main__":
    cli = argparse.ArgumentParser()
    cli.add_argument("--test", action="store_true", help="Send a test push")
    args = cli.parse_args()
    if args.test:
        send_push("Ebike hunt test", "Проверка доставки уведомлений", priority="default")
        print("Тестовое уведомление отправлено")
