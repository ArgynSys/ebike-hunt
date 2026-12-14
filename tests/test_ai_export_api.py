import asyncio
import json
import unittest
from unittest.mock import patch

from fastapi import HTTPException
from starlette.requests import Request

import server


def make_request(payload, token="test-token"):
    body = json.dumps(payload).encode("utf-8")

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/export/ai",
            "headers": [(b"x-auth-token", token.encode("utf-8"))],
            "query_string": b"",
        },
        receive,
    )


class AiExportApiTests(unittest.TestCase):
    def test_export_route_rechecks_requested_ids_and_returns_download(self):
        item = {
            "id": 4,
            "source": "avito",
            "category": "ready_72v",
            "url": "https://avito.ru/item/4",
            "title": "Аккумулятор 72V 50Ah",
            "snippet": "BMS 80A",
            "description": "Телефон +7 999 123-45-67",
            "price": 24000,
            "effective_price": 28000,
            "ah": 50,
            "wh": 3600,
            "rub_per_100wh": 777.8,
            "gain_pct": 50,
            "net_upgrade_cost": 4000,
            "drop_pct": 0,
            "is_imba": True,
            "chemistry": "NMC",
            "bms_a": 80,
            "dimensions": None,
            "delivery_available": False,
            "last_seen_at": "2026-12-14",
            "seller_type": "private",
            "city": "Новосибирск",
            "flags": {},
            "tags": [],
        }
        payload = {
            "tab": "all",
            "sort": "price",
            "ids": [4],
            "filters": {"private_only": True},
        }
        with (
            patch.object(server, "AUTH_TOKEN", "test-token"),
            patch.object(server.db, "list_items", return_value=[item]) as list_items,
        ):
            response = asyncio.run(server.export_for_ai(make_request(payload)))

        document = json.loads(response.body)
        self.assertEqual(list_items.call_args.args, ("all", "price"))
        self.assertEqual(list_items.call_args.kwargs, {"limit": 500})
        self.assertEqual(document["count"], 1)
        self.assertNotIn("+7 999 123-45-67", document["listings"][0]["description"])
        self.assertEqual(
            response.headers["content-disposition"],
            'attachment; filename="ebike-hunt-ai-review.json"',
        )

    def test_export_route_rejects_logs_tab(self):
        payload = {"tab": "logs", "sort": "price", "ids": []}
        with (
            patch.object(server, "AUTH_TOKEN", "test-token"),
            self.assertRaises(HTTPException) as error,
        ):
            asyncio.run(server.export_for_ai(make_request(payload)))
        self.assertEqual(error.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
