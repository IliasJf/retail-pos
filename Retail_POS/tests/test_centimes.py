"""Amounts are stored as whole centimes, and older databases are converted once without changing any figure."""
import os
import sqlite3
import tempfile
from contextlib import closing
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("RETAIL_POS_DATA_DIR", tempfile.mkdtemp(prefix="retailpos_tests_"))  # never the real store data
from pos import database as db  # noqa: E402


def _make_legacy(path):
    """Turn a current database back into the pre-3.3 layout: REAL columns holding amounts in DH."""
    conn = sqlite3.connect(path, isolation_level=None)
    conn.execute("PRAGMA foreign_keys = OFF")
    conn.execute("BEGIN")
    for table, cols in db.MONEY_COLUMNS.items():
        sql = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()[0]
        legacy_sql = sql.replace(f"CREATE TABLE {table}", f"CREATE TABLE {table}_old", 1).replace(" MONEY", " REAL")
        conn.execute(legacy_sql)
        names = [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]
        values = ", ".join(f"{c}/100.0" if c in cols else c for c in names)
        conn.execute(f"INSERT INTO {table}_old({', '.join(names)}) SELECT {values} FROM {table}")
        conn.execute(f"DROP TABLE {table}")
        conn.execute(f"ALTER TABLE {table}_old RENAME TO {table}")
    conn.execute("COMMIT")
    conn.close()


class CentimesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "pos.db"
        self.patch = patch.object(db, "DB_PATH", self.path)
        self.patch.start()
        db.initialize()
        self.pid = db.save_product(None, "C1", "Gum", "Food", 0.03, 0.10, 5000, None, "admin", tax_rate=20)

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def _sell(self, qty=1, tendered=1):
        lines = [{"product_id": self.pid, "qty": qty, "price": 0.10}]
        quote = db.quote_sale(lines, "admin")
        return db.create_sale(lines, "Cash", "admin", tendered, expected_lines=[l["line_total"] for l in quote["lines"]])

    def test_amounts_are_stored_as_whole_centimes(self):
        db.open_cash_shift("admin", 100.05)
        self._sell(3)
        with closing(sqlite3.connect(self.path)) as raw, raw:
            total, tendered, change, tax = raw.execute("SELECT total, amount_tendered, change_due, tax_total FROM sales").fetchone()
            self.assertEqual((total, tendered, change, tax), (30, 100, 70, 5))
            self.assertEqual(raw.execute("SELECT typeof(opening_cash), opening_cash FROM cash_shifts").fetchone(), ("integer", 10005))
        sale, items = db.sale_detail(1)
        self.assertEqual((sale["total"], sale["change_due"], items[0]["line_total"]), (0.3, 0.7, 0.3))

    def test_many_small_amounts_add_up_exactly(self):
        db.open_cash_shift("admin", 0)
        for _ in range(1000):
            self._sell()
        for _ in range(10):
            db.add_expense("Bags", "", 0.1, "admin")
        summary = db.financial_summary()
        self.assertEqual(summary["gross_sales"], 100.0)   # 1000 x 0.10, no float drift
        self.assertEqual(summary["expenses"], 1.0)
        self.assertEqual(db.cash_shift_summary(1)["cash_sales"], 100.0)
        self.assertEqual(db.get_z_report()["gross_sales"], 100.0)

    def test_old_database_is_converted_once_without_changing_any_figure(self):
        db.open_cash_shift("admin", 50.25)
        for qty in (1, 7, 13):
            self._sell(qty, 5)
        _, items = db.sale_detail(2)
        db.process_return(items[0]["id"], 2, True, "admin", "", "Cash")
        db.add_expense("Rent", "", 1234.56, "admin")
        before = (db.financial_summary(), db.get_z_report(), db.cash_shift_summary(1), [dict(r) for r in db.list_sales()])
        _make_legacy(self.path)
        with closing(sqlite3.connect(self.path)) as raw, raw:
            self.assertEqual(raw.execute("SELECT typeof(total) FROM sales LIMIT 1").fetchone()[0], "real")
            gone = raw.execute("SELECT MAX(id) FROM sales WHERE id NOT IN (SELECT sale_id FROM returns)").fetchone()[0]
            raw.execute("DELETE FROM sale_items WHERE sale_id=?", (gone,))
            raw.execute("DELETE FROM sales WHERE id=?", (gone,))
            highest = raw.execute("SELECT seq FROM sqlite_sequence WHERE name='sales'").fetchone()[0]
        db.initialize()
        db.initialize()  # a second start changes nothing
        with closing(sqlite3.connect(self.path)) as raw, raw:
            self.assertEqual(raw.execute("SELECT typeof(total) FROM sales LIMIT 1").fetchone()[0], "integer")
            self.assertEqual(raw.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertTrue(list((self.path.parent / "backups").glob("before-centimes-*.db")), "a safety copy is kept")
        after_rows = {r["id"]: dict(r) for r in db.list_sales()}
        for row in before[3]:
            if row["id"] in after_rows:
                self.assertEqual(after_rows[row["id"]], row)
        self.assertEqual(db.cash_shift_summary(1)["shift"]["opening_cash"], 50.25)
        self.assertEqual(db.list_expenses()[0]["amount"], 1234.56)
        # Receipt numbers carry on after the highest one ever used, even if that sale is gone.
        new_id, _, _ = self._sell()
        self.assertEqual(new_id, highest + 1)


if __name__ == "__main__":
    unittest.main()
