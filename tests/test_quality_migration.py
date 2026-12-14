import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import db
from workers import apply_quality_migration


class QualityMigrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = patch.object(db, "DATABASE_PATH", f"{self.tmp.name}/test.sqlite")
        self.path.start()
        db.init_db()

    def tearDown(self):
        self.path.stop()
        self.tmp.cleanup()

    def test_rescores_rows_and_restarts_yield_without_deleting_query_history(self):
        stamp = db.now()
        with db.connect() as conn:
            conn.execute("""INSERT INTO items(source,url,title,price,first_seen_at,last_seen_at,category,description)
                           VALUES('avito','https://avito.ru/good','Аккумулятор 72V 50Ah LiFePO4 CATL',30000,?,?,
                                  'ready_72v','зарядка 84V 10A')""", (stamp, stamp))
            conn.execute("""INSERT INTO items(source,url,title,price,first_seen_at,last_seen_at,category,description)
                           VALUES('ozon','https://ozon.ru/noise','Футболка с принтом Лунная призма',1099,?,?,
                                  'diy_cells','Аккумулятор LiFePO4 150Ah 72V 9600Wh')""", (stamp, stamp))
            conn.execute("""INSERT INTO queries(source,query_text,pulls,valid_found,imba_found,private_found,
                           best_rub_per_100wh) VALUES('avito','акб 72v',9,20,7,5,500)""")
            query_id = conn.execute("SELECT id FROM queries WHERE query_text='акб 72v'").fetchone()[0]
            conn.execute("""INSERT INTO query_runs(query_id,run_at,found_count,valid_found,imba_found,
                           private_found,best_rub_per_100wh) VALUES(?,?,12,8,4,3,500)""", (query_id, stamp))

        self.assertEqual(apply_quality_migration(), 2)
        self.assertEqual(apply_quality_migration(), 0)
        self.assertEqual([row["title"] for row in db.list_items()],
                         ["Аккумулятор 72V 50Ah LiFePO4 CATL"])
        with db.connect() as conn:
            query = conn.execute("SELECT pulls,valid_found,imba_found,private_found,best_rub_per_100wh FROM queries WHERE id=?",
                                 (query_id,)).fetchone()
            history_count = conn.execute("SELECT COUNT(*) FROM query_runs WHERE query_id=?", (query_id,)).fetchone()[0]
            rejected = conn.execute("SELECT is_rejected FROM items WHERE url='https://ozon.ru/noise'").fetchone()[0]
        self.assertEqual(tuple(query), (0, 0, 0, 0, None))
        self.assertEqual(history_count, 1)
        self.assertEqual(rejected, 1)


class AdditiveSchemaTests(unittest.TestCase):
    def test_previous_items_schema_gets_new_columns_without_rebuilding_table(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = f"{temp_dir}/previous.sqlite"
            patcher = patch.object(db, "DATABASE_PATH", path)
            patcher.start()
            try:
                conn = sqlite3.connect(path)
                conn.execute("""CREATE TABLE items (
                    id INTEGER PRIMARY KEY, source TEXT NOT NULL, url TEXT UNIQUE NOT NULL, title TEXT NOT NULL,
                    price INTEGER, effective_price INTEGER, ah REAL, wh REAL, rub_per_100wh REAL,
                    is_imba INTEGER NOT NULL DEFAULT 0, is_hidden INTEGER NOT NULL DEFAULT 0, flags TEXT NOT NULL DEFAULT '{}',
                    first_seen_at TEXT NOT NULL, last_seen_at TEXT NOT NULL, prev_price INTEGER, image_url TEXT,
                    category TEXT NOT NULL DEFAULT 'ready_72v', snippet TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '',
                    seller_type TEXT, gain_pct INTEGER, net_upgrade_cost INTEGER, drop_pct INTEGER NOT NULL DEFAULT 0,
                    tags TEXT NOT NULL DEFAULT '[]', build_price INTEGER, bms_a INTEGER, chemistry TEXT,
                    dimensions TEXT, city TEXT, delivery_available INTEGER NOT NULL DEFAULT 0, detail_fetched_at TEXT,
                    image_hash TEXT, image_width INTEGER, image_height INTEGER, duplicate_of INTEGER, query_region TEXT
                )""")
                conn.commit()
                conn.close()

                db.init_db()
                with db.connect() as migrated:
                    columns = {row[1] for row in migrated.execute("PRAGMA table_info(items)")}
                self.assertIn("is_rejected", columns)
                self.assertIn("detail_pending", columns)
            finally:
                patcher.stop()


if __name__ == "__main__":
    unittest.main()
