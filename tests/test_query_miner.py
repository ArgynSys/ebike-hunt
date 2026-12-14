import tempfile
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

import db
import query_miner


class QueryMinerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = patch.object(db, "DATABASE_PATH", f"{self.tmp.name}/test.sqlite")
        self.path.start()
        db.init_db()

    def tearDown(self):
        self.path.stop()
        self.tmp.cleanup()

    def test_seed_is_idempotent_and_scheduler_selects_untested_hypotheses(self):
        self.assertGreater(query_miner.seed_queries(), 0)
        self.assertEqual(query_miner.seed_queries(), 0)
        selected = query_miner.select_queries("avito", limit=3)
        self.assertEqual(len(selected), 3)
        self.assertTrue(all(row["pulls"] == 0 for row in selected))

    def test_ucb1_rewards_private_imba_yield_and_low_price(self):
        strong = {"pulls": 6, "valid_found": 8, "imba_found": 5, "private_found": 6,
                  "best_rub_per_100wh": 750}
        weak = {"pulls": 6, "valid_found": 8, "imba_found": 0, "private_found": 0,
                "best_rub_per_100wh": 1600}
        self.assertGreater(query_miner.ucb1_score(strong, total_pulls=30),
                           query_miner.ucb1_score(weak, total_pulls=30))
        self.assertEqual(query_miner.ucb1_score({"pulls": 0}), float("inf"))

    def test_good_private_find_mines_domain_terms_and_updates_query_stats(self):
        query_miner.seed_queries()
        query = query_miner.select_queries("avito", limit=1)[0]
        lot = {"title": "Аккумулятор Surron 72V 50Ah CATL", "description": "BMS JK 100A, призмы, сборка 20S",
               "category": "ready_72v", "seller_type": "private", "rub_per_100wh": 900, "is_imba": True}
        query_miner.record_query_result(query["id"], [lot], [lot], now=datetime(2026, 12, 14, tzinfo=timezone.utc))
        with db.connect() as conn:
            recorded = conn.execute("SELECT pulls,valid_found,imba_found,private_found FROM queries WHERE id=?",
                                    (query["id"],)).fetchone()
            mined = conn.execute("SELECT COUNT(*) FROM queries WHERE origin='mined'").fetchone()[0]
        self.assertEqual(tuple(recorded), (1, 1, 1, 1))
        self.assertGreater(mined, 0)

    def test_five_empty_pulls_archive_query(self):
        query_miner.seed_queries()
        query = query_miner.select_queries("wb", limit=1)[0]
        now = datetime(2026, 12, 14, tzinfo=timezone.utc)
        for n in range(5):
            query_miner.record_query_result(query["id"], [], [], now=now.replace(minute=n))
            with db.connect() as conn:
                conn.execute("UPDATE queries SET cooldown_until=NULL WHERE id=?", (query["id"],))
        with db.connect() as conn:
            row = conn.execute("SELECT pulls,zero_streak,archived_at FROM queries WHERE id=?", (query["id"],)).fetchone()
        self.assertEqual(row["pulls"], 5)
        self.assertEqual(row["zero_streak"], 5)
        self.assertIsNotNone(row["archived_at"])


if __name__ == "__main__":
    unittest.main()
