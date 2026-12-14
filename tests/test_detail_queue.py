import tempfile
import unittest
from unittest.mock import patch

import db
from filter import evaluate_listing


class DetailQueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = patch.object(db, "DATABASE_PATH", f"{self.tmp.name}/test.sqlite")
        self.path.start()
        db.init_db()

    def tearDown(self):
        self.path.stop()
        self.tmp.cleanup()

    def test_incomplete_private_pack_is_hidden_until_detail_fetch_finishes(self):
        candidate = evaluate_listing({"source": "avito", "url": "https://avito.ru/item/incomplete",
            "title": "Аккумулятор 72V", "price": 18000, "seller_type": "private"})
        self.assertFalse(candidate["shortlist"])
        self.assertTrue(candidate["needs_detail"])
        item_id, _, _, _ = db.save_item(candidate)
        db.queue_detail(item_id, 400)
        self.assertEqual(db.list_items(), [])
        self.assertEqual(len(db.next_detail_jobs("avito")), 1)

        db.complete_detail(item_id, "Li-ion 72V 50Ah, BMS 80A, зарядка 84V 10A")
        self.assertEqual(len(db.list_items()), 1)
        with db.connect() as conn:
            row = conn.execute("SELECT ah,detail_pending,is_rejected FROM items WHERE id=?", (item_id,)).fetchone()
        self.assertEqual(tuple(row), (50.0, 0, 0))

    def test_private_pack_without_voltage_is_queued_for_detail_review(self):
        candidate = evaluate_listing({"title": "Аккумулятор 50Ah", "price": 18000,
                                      "seller_type": "private"})
        self.assertFalse(candidate["shortlist"])
        self.assertTrue(candidate["needs_detail"])


if __name__ == "__main__":
    unittest.main()
