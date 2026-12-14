import tempfile
import unittest
from unittest.mock import patch

import db
from filter import evaluate_listing


class RelistingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = patch.object(db, "DATABASE_PATH", f"{self.tmp.name}/test.sqlite")
        self.path.start()
        db.init_db()

    def tearDown(self):
        self.path.stop()
        self.tmp.cleanup()

    def test_same_city_and_photo_repost_merges_and_tracks_price_drop(self):
        first = evaluate_listing({"source": "avito", "url": "https://avito.ru/item/one", "city": "Новосибирск",
            "image_url": "https://cdn-a.example/item.jpg", "image_hash": "ffffffffffffffff",
            "image_width": 800, "image_height": 600, "title": "Аккумулятор 72V 50Ah LiFePO4 CATL",
            "price": 40000, "snippet": "зарядка 84V 10A"})
        second = evaluate_listing({"source": "avito", "url": "https://avito.ru/item/two", "city": "Новосибирск",
            "image_url": "https://cdn-b.example/repost.jpg", "image_hash": "fffffffffffffffe",
            "image_width": 1600, "image_height": 1200, "title": "Аккумулятор 72V 50Ah LiFePO4 CATL комплект",
            "price": 33000, "snippet": "зарядка 84V 10A"})
        first_id, inserted, _, _ = db.save_item(first)
        self.assertTrue(inserted)
        second_id, inserted, previous, dropped = db.save_item(second)
        self.assertEqual(second_id, first_id)
        self.assertFalse(inserted)
        self.assertEqual(previous, 40000)
        self.assertTrue(dropped)
        with db.connect() as conn:
            rows = conn.execute("SELECT id,price,prev_price,drop_pct,url FROM items").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["price"], 33000)
        self.assertEqual(rows[0]["prev_price"], 40000)
        self.assertEqual(rows[0]["drop_pct"], 18)
        self.assertEqual(rows[0]["url"], "https://avito.ru/item/two")

    def test_explicit_different_city_blocks_title_only_match(self):
        left = {"title": "Аккумулятор 72V 50Ah CATL", "city": "Новосибирск"}
        right = {"title": "Аккумулятор 72V 50Ah CATL", "city": "Москва"}
        self.assertEqual(db.listing_similarity(left, right), 0)


if __name__ == "__main__":
    unittest.main()
