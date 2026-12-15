from pathlib import Path
from .backups import restored_copy, verify_backup
import json
import re
from math import isfinite
import hashlib
import secrets
import sqlite3
import threading
import time
from datetime import date, datetime
from .paths import DB_PATH
from .pricing import line_total, round_money, sale_total, tax_included, tax_summary, to_decimal
from .promotions import best_offer, validate_offer
from . import network


class ClosingConnection(sqlite3.Connection):
    """Commit/rollback on context exit and also release the SQLite handle."""
    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


# Amounts of money that are added up in reports (totals, TVA, tenders, cash, refunds, payments,
# expenses) are stored as whole centimes in columns declared MONEY, so sums are exact.
# Unit prices and unit costs stay decimal rates: a pack of 24 bought for 50 DH costs 2.0833 a piece.
MONEY_COLUMNS = {
    "sales": ("total", "amount_tendered", "change_due", "tax_total", "points_value"),
    "sale_items": ("line_total", "tax_amount"),
    "purchases": ("total", "paid_amount"),
    "purchase_items": ("line_total",),
    "supplier_payments": ("amount",),
    "cash_shifts": ("opening_cash", "expected_cash", "counted_cash", "variance"),
    "cash_movements": ("amount",),
    "returns": ("refund_total", "points_refund_value"),
    "return_items": ("tax_amount",),
    "expenses": ("amount",),
}


def _c(amount):
    """An amount in DH -> whole centimes for a MONEY column (half-up, like every price in the app)."""
    if amount is None:
        return None
    return int((to_decimal(amount) * 100).to_integral_value(rounding="ROUND_HALF_UP"))


def _money_from_db(raw):
    """MONEY column -> DH. Values are whole centimes; anything else is an unconverted legacy value."""
    text = raw.decode("ascii")
    if text.lstrip("-").isdigit():
        return int(text) / 100
    return float(text)


sqlite3.register_converter("MONEY", _money_from_db)


def connect():
    conn = sqlite3.connect(DB_PATH, timeout=15, factory=ClosingConnection, detect_types=sqlite3.PARSE_DECLTYPES)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA busy_timeout = 15000")
    return conn


def _columns(conn, table):
    return {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}


def initialize():
    if network.enabled():
        return
    with connect() as conn:
        conn.execute("PRAGMA journal_mode = WAL")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.executescript("""
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            barcode TEXT UNIQUE,
            scale_code TEXT,
            base_unit TEXT NOT NULL DEFAULT 'piece',
            name TEXT NOT NULL,
            category TEXT NOT NULL DEFAULT '',
            cost_price REAL NOT NULL DEFAULT 0 CHECK(cost_price >= 0),
            price REAL NOT NULL DEFAULT 0 CHECK(price >= 0),
            stock REAL NOT NULL DEFAULT 0 CHECK(stock >= 0),
            image_path TEXT,
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS promotions (
            id INTEGER PRIMARY KEY,
            product_id INTEGER NOT NULL REFERENCES products(id),
            name TEXT NOT NULL,
            starts_on TEXT NOT NULL,
            ends_on TEXT NOT NULL,
            kind TEXT NOT NULL,
            value REAL NOT NULL,
            bundle_qty INTEGER NOT NULL,
            coupon TEXT NOT NULL DEFAULT '',
            members_only INTEGER NOT NULL DEFAULT 0,
            active INTEGER NOT NULL DEFAULT 1
        );
        CREATE INDEX IF NOT EXISTS idx_promotions_product ON promotions(product_id, active);
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'cashier' CHECK(role IN ('admin','supervisor','cashier')),
            active INTEGER NOT NULL DEFAULT 1,
            must_change_password INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS sales (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            total MONEY NOT NULL,
            payment_method TEXT NOT NULL DEFAULT 'Cash',
            currency TEXT NOT NULL DEFAULT 'USD',
            cashier TEXT NOT NULL DEFAULT '',
            amount_tendered MONEY NOT NULL DEFAULT 0,
            change_due MONEY NOT NULL DEFAULT 0,
            customer_id INTEGER,
            shift_id INTEGER,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS price_override_approvals (
            id INTEGER PRIMARY KEY,
            token_hash TEXT NOT NULL UNIQUE,
            cashier TEXT NOT NULL,
            approver TEXT NOT NULL,
            product_id INTEGER NOT NULL REFERENCES products(id),
            quantity REAL NOT NULL,
            regular_price REAL NOT NULL,
            unit_price REAL NOT NULL,
            reason TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            sale_id INTEGER REFERENCES sales(id),
            used_at TEXT
        );
        CREATE TABLE IF NOT EXISTS held_sales (
            id TEXT PRIMARY KEY,
            cashier TEXT NOT NULL,
            payload TEXT NOT NULL,
            revision INTEGER NOT NULL DEFAULT 1,
            sale_id INTEGER REFERENCES sales(id),
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS sale_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sale_id INTEGER NOT NULL REFERENCES sales(id) ON DELETE CASCADE,
            product_id INTEGER,
            product_name TEXT NOT NULL,
            barcode TEXT,
            quantity REAL NOT NULL,
            unit_price REAL NOT NULL,
            line_total MONEY NOT NULL,
            cost_price REAL NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS stock_movements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER,
            product_name TEXT NOT NULL,
            movement_type TEXT NOT NULL,
            quantity REAL NOT NULL,
            note TEXT DEFAULT '',
            username TEXT DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS customers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            phone TEXT DEFAULT '',
            email TEXT DEFAULT '',
            points INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS suppliers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            contact_name TEXT DEFAULT '',
            phone TEXT DEFAULT '',
            email TEXT DEFAULT '',
            address TEXT DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS purchases (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            supplier_id INTEGER,
            supplier_name TEXT NOT NULL,
            total MONEY NOT NULL,
            paid_amount MONEY NOT NULL DEFAULT 0,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS supplier_payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            supplier_id INTEGER NOT NULL,
            amount MONEY NOT NULL,
            note TEXT DEFAULT '',
            paid_by TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS purchase_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            purchase_id INTEGER NOT NULL REFERENCES purchases(id) ON DELETE CASCADE,
            product_id INTEGER,
            product_name TEXT NOT NULL,
            quantity REAL NOT NULL,
            unit_cost REAL NOT NULL,
            line_total MONEY NOT NULL
        );
        CREATE TABLE IF NOT EXISTS backup_runs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            reason TEXT NOT NULL,
            username TEXT NOT NULL,
            z_report_id INTEGER,
            path TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'PENDING',
            started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            verified_at TEXT,
            error TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS z_reports (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            business_date TEXT NOT NULL UNIQUE,
            snapshot TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS cash_shifts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            cashier TEXT NOT NULL,
            opening_cash MONEY NOT NULL DEFAULT 0,
            expected_cash MONEY NOT NULL DEFAULT 0,
            counted_cash MONEY,
            variance MONEY,
            status TEXT NOT NULL DEFAULT 'OPEN',
            opened_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            closed_at TEXT
        );
        CREATE TABLE IF NOT EXISTS cash_movements (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shift_id INTEGER NOT NULL REFERENCES cash_shifts(id),
            movement_type TEXT NOT NULL,
            amount MONEY NOT NULL,
            note TEXT DEFAULT '',
            username TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS returns (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sale_id INTEGER NOT NULL,
            cashier TEXT NOT NULL,
            shift_id INTEGER,
            refund_total MONEY NOT NULL,
            refund_method TEXT NOT NULL,
            reason TEXT DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS return_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            return_id INTEGER NOT NULL REFERENCES returns(id) ON DELETE CASCADE,
            sale_item_id INTEGER NOT NULL,
            product_id INTEGER,
            product_name TEXT NOT NULL,
            quantity REAL NOT NULL,
            refund_price REAL NOT NULL,
            cost_at_sale REAL NOT NULL DEFAULT 0,
            restocked INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS expenses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            category TEXT NOT NULL,
            description TEXT DEFAULT '',
            amount MONEY NOT NULL,
            created_by TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS activity_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            action TEXT NOT NULL,
            details TEXT DEFAULT '',
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS product_batches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL,
            batch_number TEXT NOT NULL DEFAULT '',
            expiry_date TEXT,
            quantity_received REAL NOT NULL DEFAULT 0,
            quantity_remaining REAL NOT NULL DEFAULT 0,
            purchase_id INTEGER,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS product_units (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER NOT NULL REFERENCES products(id),
            unit_name TEXT NOT NULL,
            conversion_factor REAL NOT NULL CHECK(conversion_factor > 0),
            barcode TEXT UNIQUE,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(product_id, unit_name)
        );
        CREATE TABLE IF NOT EXISTS stocktake_sessions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            reference TEXT NOT NULL UNIQUE,
            status TEXT NOT NULL DEFAULT 'DRAFT' CHECK(status IN ('DRAFT','APPROVED','CANCELLED')),
            notes TEXT DEFAULT '',
            created_by TEXT NOT NULL,
            approved_by TEXT,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            approved_at TEXT
        );
        CREATE TABLE IF NOT EXISTS stocktake_lines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER NOT NULL REFERENCES stocktake_sessions(id) ON DELETE CASCADE,
            product_id INTEGER NOT NULL REFERENCES products(id),
            book_qty REAL NOT NULL,
            counted_qty REAL NOT NULL DEFAULT 0,
            counted INTEGER NOT NULL DEFAULT 0,
            last_counted_by TEXT DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(session_id, product_id)
        );
        CREATE TABLE IF NOT EXISTS stocktake_count_entries (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            session_id INTEGER NOT NULL REFERENCES stocktake_sessions(id) ON DELETE CASCADE,
            product_id INTEGER NOT NULL REFERENCES products(id),
            entered_qty REAL NOT NULL,
            unit_name TEXT NOT NULL,
            conversion_factor REAL NOT NULL,
            base_qty REAL NOT NULL,
            barcode TEXT DEFAULT '',
            username TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """)
        # Add columns when upgrading an earlier project database.
        migrations = {
            "products": {"tax_rate": "REAL NOT NULL DEFAULT 0", "base_unit": "TEXT NOT NULL DEFAULT 'piece'", "cost_price": "REAL NOT NULL DEFAULT 0", "image_path": "TEXT", "active": "INTEGER NOT NULL DEFAULT 1", "updated_at": "TEXT", "scale_code": "TEXT"},
            "sales": {"cashier": "TEXT NOT NULL DEFAULT ''", "amount_tendered": "MONEY NOT NULL DEFAULT 0", "change_due": "MONEY NOT NULL DEFAULT 0", "customer_id": "INTEGER", "shift_id": "INTEGER", "receipt_store": "TEXT NOT NULL DEFAULT ''", "tax_total": "MONEY NOT NULL DEFAULT 0", "receipt_tax_id": "TEXT NOT NULL DEFAULT ''", "receipt_address": "TEXT NOT NULL DEFAULT ''", "points_redeemed": "INTEGER NOT NULL DEFAULT 0", "points_value": "MONEY NOT NULL DEFAULT 0"},
            "sale_items": {"cost_price": "REAL NOT NULL DEFAULT 0", "price_adjustment": "TEXT NOT NULL DEFAULT ''", "receipt_unit": "TEXT NOT NULL DEFAULT ''", "tax_rate": "REAL NOT NULL DEFAULT 0", "tax_amount": "MONEY NOT NULL DEFAULT 0"},
            "returns": {"shift_id": "INTEGER", "approved_by": "TEXT NOT NULL DEFAULT ''", "points_restored": "INTEGER NOT NULL DEFAULT 0", "points_refund_value": "MONEY NOT NULL DEFAULT 0"},
            "purchases": {"paid_amount": "MONEY NOT NULL DEFAULT 0", "delivery_note": "TEXT NOT NULL DEFAULT ''"},
            "stock_movements": {"username": "TEXT DEFAULT ''"},
            "users": {"must_change_password": "INTEGER NOT NULL DEFAULT 0"},
            "return_items": {"tax_amount": "MONEY NOT NULL DEFAULT 0"},
        }
        for table, fields in migrations.items():
            existing = _columns(conn, table)
            for name, definition in fields.items():
                if name not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {definition}")
        _allow_supervisor_role(conn)
        conn.execute("""CREATE TABLE IF NOT EXISTS drawer_openings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            shift_id INTEGER,
            username TEXT NOT NULL,
            approved_by TEXT NOT NULL,
            reason TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        conn.execute("""CREATE TABLE IF NOT EXISTS login_failures (
            account TEXT PRIMARY KEY,
            failures INTEGER NOT NULL DEFAULT 0,
            locked_until REAL NOT NULL DEFAULT 0
        )""")
        conn.execute("UPDATE products SET updated_at=CURRENT_TIMESTAMP WHERE updated_at IS NULL")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_products_scale_code ON products(scale_code) WHERE scale_code IS NOT NULL AND scale_code <> ''")
        # Preserve existing on-hand inventory as an opening lot so new FEFO sales work after upgrade.
        conn.execute("""INSERT INTO product_batches(product_id,batch_number,expiry_date,quantity_received,quantity_remaining)
                        SELECT p.id, 'OPENING-' || p.id, NULL, p.stock, p.stock
                        FROM products p WHERE p.stock>0 AND NOT EXISTS
                        (SELECT 1 FROM product_batches b WHERE b.product_id=p.id)""")
        defaults = {"store_name": "Retail POS", "currency": "USD", "language": "en", "low_stock_threshold": "5", "auto_backup_enabled": "1", "scale_barcode_enabled": "1", "scale_barcode_prefixes": "20=weight,21=price",
                    "currency_symbol": "$", "currency_symbol_after": "0", "default_tax_rate": "0", "tax_id": "", "store_address": "",
                    "quick_cash": "10,20,50,100", "loyalty_point_value": "0.01"}
        for key, value in defaults.items():
            conn.execute("INSERT OR IGNORE INTO settings(key,value) VALUES(?,?)", (key, value))
        if not conn.execute("SELECT 1 FROM users LIMIT 1").fetchone():
            _insert_user(conn, "admin", DEFAULT_ADMIN_PASSWORD, "admin", must_change=True)
        # Older databases: force a change if the built-in admin still has the published password.
        admin = conn.execute("SELECT id,password_hash FROM users WHERE username='admin' AND must_change_password=0").fetchone()
        if admin and _password_matches(admin["password_hash"], DEFAULT_ADMIN_PASSWORD):
            conn.execute("UPDATE users SET must_change_password=1 WHERE id=?", (admin["id"],))
    _store_money_in_centimes()


DEFAULT_ADMIN_PASSWORD = "admin123"
ROLES = ("admin", "supervisor", "cashier")
# Roles that may approve a cashier's price change or refund, change prices at their own
# register, process returns directly and close the business day.
MANAGER_ROLES = ("admin", "supervisor")
PAYMENT_METHODS = ("Cash", "Card", "Other")
MIN_PASSWORD_LENGTH = 8
LOGIN_MAX_FAILURES = 5
LOGIN_LOCK_SECONDS = 5 * 60
# Wall-clock time, stored in the database, so a lock survives a restart of the app or the server.
_lockout_clock = time.time


def _hash_password(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), 240000).hex()
    return f"{salt}${digest}"


def _password_matches(stored_hash, password):
    try:
        salt, expected = stored_hash.split("$", 1)
        actual = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("ascii"), 240000).hex()
        return secrets.compare_digest(actual, expected)
    except (ValueError, TypeError, AttributeError):
        return False


def _store_money_in_centimes():
    """Databases made before 3.3 keep amounts as decimal numbers: rebuild those tables with MONEY columns
    holding whole centimes. Runs once, in one transaction, after a safety copy of the database."""
    conn = sqlite3.connect(DB_PATH, timeout=15, isolation_level=None)
    try:
        todo = {}
        for table, cols in MONEY_COLUMNS.items():
            types = {row[1]: (row[2] or "").upper() for row in conn.execute(f"PRAGMA table_info({table})")}
            legacy = [col for col in cols if col in types and types[col] != "MONEY"]
            if legacy:
                todo[table] = legacy
        if not todo:
            return
        has_data = any(conn.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone() for table in todo)
        if has_data:
            stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
            safety = Path(DB_PATH).parent / "backups" / f"before-centimes-{stamp}.db"
            safety.parent.mkdir(parents=True, exist_ok=True)
            copy = sqlite3.connect(safety)
            try:
                conn.backup(copy)
            finally:
                copy.close()
        conn.execute("PRAGMA foreign_keys = OFF")
        conn.execute("BEGIN IMMEDIATE")
        try:
            for table, legacy in todo.items():
                create_sql = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()[0]
                indexes = [row[0] for row in conn.execute(
                    "SELECT sql FROM sqlite_master WHERE type='index' AND tbl_name=? AND sql IS NOT NULL", (table,))]
                # Keep the highest id ever used, so receipt and return numbers are never handed out twice.
                sequence = conn.execute("SELECT seq FROM sqlite_sequence WHERE name=?", (table,)).fetchone() \
                    if conn.execute("SELECT 1 FROM sqlite_master WHERE name='sqlite_sequence'").fetchone() else None
                new_sql = re.sub(rf"^CREATE TABLE\s+(\"?{table}\"?)", f"CREATE TABLE {table}__centimes", create_sql, count=1)
                for col in legacy:
                    new_sql, changed = re.subn(rf"(\b{col}\s+)REAL\b", r"\1MONEY", new_sql, count=1)
                    if not changed:
                        raise RuntimeError(f"Cannot convert {table}.{col} to centimes.")
                conn.execute(new_sql)
                cols = [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]
                values = ", ".join(f"CAST(ROUND({col}*100) AS INTEGER)" if col in legacy else col for col in cols)
                conn.execute(f"INSERT INTO {table}__centimes({', '.join(cols)}) SELECT {values} FROM {table}")
                conn.execute(f"DROP TABLE {table}")
                conn.execute(f"ALTER TABLE {table}__centimes RENAME TO {table}")
                for index_sql in indexes:
                    conn.execute(index_sql)
                if sequence:
                    conn.execute("UPDATE sqlite_sequence SET seq=MAX(seq,?) WHERE name=?", (sequence[0], table))
            if conn.execute("PRAGMA foreign_key_check").fetchone():
                raise RuntimeError("Foreign keys broke while converting amounts to centimes.")
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()


def _allow_supervisor_role(conn):
    """Databases made before the supervisor role only accept admin and cashier: rebuild the users table."""
    sql = conn.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='users'").fetchone()[0]
    if "'supervisor'" in sql:
        return
    conn.execute("ALTER TABLE users RENAME TO users_before_supervisor")
    conn.execute("""CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'cashier' CHECK(role IN ('admin','supervisor','cashier')),
            active INTEGER NOT NULL DEFAULT 1,
            must_change_password INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
    conn.execute("""INSERT INTO users(id,username,password_hash,role,active,must_change_password,created_at)
                    SELECT id,username,password_hash,role,active,must_change_password,created_at
                    FROM users_before_supervisor""")
    conn.execute("DROP TABLE users_before_supervisor")


def _insert_user(conn, username, password, role, must_change=False):
    conn.execute("INSERT INTO users(username,password_hash,role,must_change_password) VALUES(?,?,?,?)",
                 (username.strip(), _hash_password(password), role, 1 if must_change else 0))


def reset_login_failures(username=None):
    """Forget failed sign-ins: for one account (after an admin resets its password), or all of them."""
    if network.enabled() or not Path(DB_PATH).exists():
        return
    with connect() as conn:
        if not conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='login_failures'").fetchone():
            return
        if username is None:
            conn.execute("DELETE FROM login_failures")
        else:
            conn.execute("DELETE FROM login_failures WHERE account=?", (username.strip().casefold(),))


def _check_login_lock(conn, key):
    row = conn.execute("SELECT locked_until FROM login_failures WHERE account=?", (key,)).fetchone()
    now = _lockout_clock()
    if row and row["locked_until"] > now:
        minutes = max(1, round((row["locked_until"] - now) / 60))
        raise ValueError(f"Too many failed sign-in attempts for this account. Try again in {minutes} minute(s).")


def _record_login_result(conn, key, success):
    if success:
        conn.execute("DELETE FROM login_failures WHERE account=?", (key,))
        return
    conn.execute("""INSERT INTO login_failures(account,failures) VALUES(?,1)
                    ON CONFLICT(account) DO UPDATE SET failures=failures+1""", (key,))
    failures = conn.execute("SELECT failures FROM login_failures WHERE account=?", (key,)).fetchone()["failures"]
    if failures >= LOGIN_MAX_FAILURES:
        conn.execute("UPDATE login_failures SET failures=0, locked_until=? WHERE account=?",
                     (_lockout_clock() + LOGIN_LOCK_SECONDS, key))


def verify_login(username, password):
    """Return the user dict, None for a wrong password, or raise ValueError while the account is locked."""
    if network.enabled():
        payload = network.request("POST", "/auth/login", json_data={"username": username.strip(), "password": password})
        network.set_token(payload.get("token"))
        return payload.get("user")
    return _verify_credentials(username, password)


def _verify_credentials(username, password):
    key = username.strip().casefold()
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")  # two tills guessing at once still count every attempt
        _check_login_lock(conn, key)
        row = conn.execute("SELECT id,username,password_hash,role,must_change_password FROM users WHERE username=? AND active=1",
                           (username.strip(),)).fetchone()
        success = bool(row) and _password_matches(row["password_hash"], password)
        _record_login_result(conn, key, success)
    if not success:
        return None
    return {"id": row["id"], "username": row["username"], "role": row["role"],
            "must_change_password": bool(row["must_change_password"])}


def check_password(username, password):
    """Like verify_login, with the same lockout counting, but never signs anyone in (unlocking a till)."""
    if network.enabled():
        return network.request("POST", "/auth/check", json_data={"username": username.strip(), "password": password})
    return _verify_credentials(username, password)


def log_till_lock(username):
    if network.enabled():
        network.request("POST", "/till/lock", json_data={})
        return
    with connect() as conn:
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)", (username, "TILL_LOCK", ""))


def unlock_till(locked_user, username, password):
    """The cashier who locked the till, or any supervisor or administrator, unlocks it. Returns who unlocked."""
    if network.enabled():
        return network.request("POST", "/till/unlock", json_data={"username": username.strip(), "password": password})["unlocked_by"]
    user = check_password(username, password)
    if not user:
        raise ValueError("Wrong password.")
    if user["username"] != locked_user and user["role"] not in MANAGER_ROLES:
        raise ValueError(f"Only {locked_user} or a supervisor or administrator can unlock this till.")
    details = "" if user["username"] == locked_user else f"by {user['username']}"
    with connect() as conn:
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)", (locked_user, "TILL_UNLOCK", details))
    return user["username"]


def session_user(user_id):
    """Current state of a signed-in user, or None if the account was disabled or removed (server use)."""
    with connect() as conn:
        row = conn.execute("SELECT id,username,role,must_change_password FROM users WHERE id=? AND active=1",
                           (int(user_id),)).fetchone()
    if not row:
        return None
    return {"id": row["id"], "username": row["username"], "role": row["role"],
            "must_change_password": bool(row["must_change_password"])}


def default_admin_pending():
    """True while the built-in admin account still has to replace the published default password."""
    if network.enabled():
        return False
    with connect() as conn:
        return conn.execute("SELECT 1 FROM users WHERE username='admin' AND active=1 AND must_change_password=1").fetchone() is not None


def change_own_password(username, old_password, new_password):
    if network.enabled():
        network.request("POST", "/auth/change-password",
                        json_data={"old_password": old_password, "new_password": new_password})
        return
    if len(new_password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Choose a new password of at least {MIN_PASSWORD_LENGTH} characters.")
    if new_password == old_password:
        raise ValueError("The new password must be different from the current one.")
    user = verify_login(username, old_password)
    if not user:
        raise ValueError("The current password is incorrect.")
    with connect() as conn:
        conn.execute("UPDATE users SET password_hash=?,must_change_password=0 WHERE id=?",
                     (_hash_password(new_password), user["id"]))
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)",
                     (user["username"], "PASSWORD_CHANGE", "Changed own password"))


def create_user(username, password, role="cashier"):
    if network.enabled():
        network.request("POST", "/users", json_data={"username": username.strip(), "password": password, "role": role})
        return
    username = username.strip()
    if not username or len(password) < 8:
        raise ValueError("Enter a username and a password of at least 8 characters.")
    if role not in ROLES:
        raise ValueError("Role must be admin, supervisor or cashier.")
    with connect() as conn:
        _insert_user(conn, username, password, role)


def list_users():
    if network.enabled():
        return network.request("GET", "/users")
    with connect() as conn:
        return conn.execute("SELECT id,username,role,active,created_at FROM users ORDER BY username").fetchall()


def set_user_active(user_id, active):
    if network.enabled():
        network.request("PATCH", f"/users/{int(user_id)}", json_data={"active": bool(active)})
        return
    with connect() as conn:
        conn.execute("UPDATE users SET active=? WHERE id=?", (1 if active else 0, user_id))


def reset_user_password(user_id, password):
    if network.enabled():
        network.request("POST", f"/users/{int(user_id)}/reset-password", json_data={"password": password})
        return
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError("Password must contain at least 8 characters.")
    with connect() as conn:
        # The administrator knows this temporary password, so the user must replace it at next sign-in.
        conn.execute("UPDATE users SET password_hash=?,must_change_password=1 WHERE id=?", (_hash_password(password), user_id))
        row = conn.execute("SELECT username FROM users WHERE id=?", (user_id,)).fetchone()
        if row:  # a new password from the administrator also lifts a sign-in lock
            conn.execute("DELETE FROM login_failures WHERE account=?", (row["username"].casefold(),))


def get_setting(key, default=""):
    if network.enabled() and key == "language":
        return network.get_local_preference("language", default)
    if network.enabled():
        result = network.request("GET", f"/settings/{key}")
        return result.get("value", default)
    with connect() as conn:
        row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(key, value):
    if network.enabled() and key == "language":
        network.set_local_preference("language", str(value))
        return
    if network.enabled():
        network.request("PUT", f"/settings/{key}", json_data={"value": str(value)})
        return
    with connect() as conn:
        conn.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, str(value)))


def get_product(product_id):
    if network.enabled():
        return network.localize_product(network.request("GET", f"/products/{int(product_id)}"))
    with connect() as conn:
        return conn.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()


# Stock in batches whose expiry date has passed: it stays in stock (to be written off) but cannot be sold.
_EXPIRED_QTY = """(SELECT COALESCE(SUM(b.quantity_remaining),0) FROM product_batches b
    WHERE b.product_id=p.id AND b.quantity_remaining>0 AND b.expiry_date IS NOT NULL
      AND date(b.expiry_date)<date('now','localtime')) AS expired_quantity"""


def find_product_by_barcode(barcode):
    if network.enabled():
        return network.localize_product(network.request("GET", "/products/by-barcode", params={"barcode": barcode.strip()}))
    with connect() as conn:
        row = conn.execute(f"SELECT p.*,{_EXPIRED_QTY} FROM products p WHERE p.barcode=? AND p.active=1", (barcode.strip(),)).fetchone()
        if row:
            result = dict(row); result["scan_factor"] = 1.0; result["scan_unit_name"] = result.get("base_unit") or "piece"
            return result
        packaged = conn.execute(f"""SELECT p.*,u.conversion_factor AS scan_factor,u.unit_name AS scan_unit_name,{_EXPIRED_QTY}
            FROM product_units u JOIN products p ON p.id=u.product_id
            WHERE u.barcode=? AND p.active=1""", (barcode.strip(),)).fetchone()
        return dict(packaged) if packaged else None


def find_product_by_scale_code(scale_code):
    code = str(scale_code or "").strip()
    if not code:
        return None
    if network.enabled():
        return network.localize_product(network.request("GET", "/products/by-scale-code", params={"scale_code": code}))
    with connect() as conn:
        row = conn.execute(f"SELECT p.*,{_EXPIRED_QTY} FROM products p WHERE p.scale_code=? AND p.active=1", (code,)).fetchone()
        return dict(row) if row else None


SALE_PROBLEMS = ("switched_off", "no_stock", "expired")


def product_sale_status(code):
    """What a till needs to know about a barcode, pack barcode or scale label before selling it,
    including products that are switched off, and every reason it cannot be sold:
    "switched_off" (removed from sale), "no_stock" (the system shows none) or "expired"
    (everything in stock is past its expiry date). Returns {"found": False} for unknown codes."""
    code = str(code or "").strip()
    if network.enabled():
        return network.request("GET", "/products/sale-status", params={"code": code})
    if not code:
        return {"found": False, "code": code}
    with connect() as conn:
        row = conn.execute(f"SELECT p.*,{_EXPIRED_QTY} FROM products p WHERE p.barcode=?", (code,)).fetchone()
        if not row:
            row = conn.execute(f"""SELECT p.*,{_EXPIRED_QTY} FROM product_units u JOIN products p ON p.id=u.product_id
                                   WHERE u.barcode=?""", (code,)).fetchone()
        if not row:
            plu = code if len(code) == 5 and code.isdigit() else None
            if plu is None and len(code) == 13 and code.isdigit():
                from .scale_barcodes import decode_scale_barcode
                try:
                    decoded = decode_scale_barcode(code, _setting(conn, "scale_barcode_prefixes", "20=weight,21=price"))
                except ValueError:
                    decoded = None
                plu = decoded["plu"] if decoded else None
            if plu:
                row = conn.execute(f"SELECT p.*,{_EXPIRED_QTY} FROM products p WHERE p.scale_code=?", (plu,)).fetchone()
        if not row:
            return {"found": False, "code": code}
        product = dict(row)
        today = datetime.now().strftime("%Y-%m-%d")
        offers = conn.execute("""SELECT name,kind,value,bundle_qty,coupon,members_only FROM promotions
                                 WHERE product_id=? AND active=1 AND starts_on<=? AND ends_on>=? ORDER BY id""",
                              (product["id"], today, today)).fetchall()
    stock = float(product["stock"] or 0)
    expired = min(stock, float(product.get("expired_quantity") or 0))
    sellable = max(0.0, stock - expired)
    problems = []
    if not product["active"]:
        problems.append("switched_off")
    if stock <= 1e-9:
        problems.append("no_stock")
    elif sellable <= 1e-9:
        problems.append("expired")
    rate = product.get("tax_rate")
    return {"found": True, "code": code,
            "product": {key: product.get(key) for key in ("id", "barcode", "scale_code", "name", "category", "price",
                                                          "base_unit", "active", "image_path")},
            "tax_rate": float(rate) if rate is not None else 0.0, "stock": stock, "sellable_quantity": sellable,
            "expired_quantity": expired, "problems": problems, "sellable": not problems,
            "promotions": [dict(offer) for offer in offers]}


def _setting(conn, key, default=""):
    row = conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return row[0] if row else default


def fix_product_for_sale(product_id, action, username, quantity=None, approver=None, password=None):
    """Make a product sellable from the till, without leaving the register.
    action "switch_on": put a switched-off product back on sale.
    action "set_stock": the counted quantity on the shelf replaces the system's stock.
    A supervisor or administrator signed in at the till may do this; a cashier needs a different
    manager to type their username and password. Every fix is written to the activity log."""
    if action not in ("switch_on", "set_stock"):
        raise ValueError("Unknown fix.")
    if network.enabled():
        return network.request("POST", f"/products/{int(product_id)}/sale-fix", json_data={
            "action": action, "quantity": quantity, "approver": approver or "", "password": password or ""})
    with connect() as conn:
        user = conn.execute("SELECT role FROM users WHERE username=? AND active=1", (username,)).fetchone()
    if not user:
        raise ValueError("Your account is not active.")
    # Checked before opening the write transaction: verify_login writes the sign-in lock table.
    if user["role"] in MANAGER_ROLES:
        approved_by = username
    elif not approver or not password:
        raise ValueError("Approval requires a different active administrator or supervisor.")
    else:
        approved_by = _verify_supervisor(username, approver, password)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        product = conn.execute("SELECT id,name,stock,active FROM products WHERE id=?", (int(product_id),)).fetchone()
        if not product:
            raise ValueError("Product not found.")
        if action == "switch_on":
            conn.execute("UPDATE products SET active=1,updated_at=CURRENT_TIMESTAMP WHERE id=?", (product["id"],))
            details = f"{product['name']} switched back on for sale at the till"
        else:
            counted = float(quantity) if quantity is not None else -1
            if not isfinite(counted) or counted < 0:
                raise ValueError("Enter the quantity counted on the shelf (zero or more).")
            delta = counted - float(product["stock"])
            if delta < 0:
                _consume_batches(conn, product["id"], -delta, allow_expired=True)
            elif delta > 0:
                _add_batch(conn, product["id"], delta, f"TILL-COUNT-{datetime.now().strftime('%Y%m%d%H%M%S')}")
            conn.execute("UPDATE products SET stock=?,updated_at=CURRENT_TIMESTAMP WHERE id=?", (counted, product["id"]))
            conn.execute("INSERT INTO stock_movements(product_id,product_name,movement_type,quantity,note,username) VALUES(?,?,?,?,?,?)",
                         (product["id"], product["name"], "ADJUSTMENT", delta, f"Counted at the till by {username}; approved by {approved_by}", username))
            details = f"{product['name']} stock corrected at the till from {float(product['stock']):g} to {counted:g}"
        if approved_by != username:
            details += f"; approved by {approved_by}"
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)", (username, "SALE_FIX", details))
    return {"ok": True, "approved_by": approved_by}


def search_products(query="", active_only=True):
    if network.enabled():
        rows = network.request("GET", "/products", params={"q": query, "active_only": str(bool(active_only)).lower()})
        return network.localize_products(rows)
    where = "WHERE (name LIKE ? OR barcode LIKE ? OR scale_code LIKE ? OR category LIKE ?)"
    params = [f"%{query}%"] * 4
    if active_only:
        where += " AND active=1"
    with connect() as conn:
        return conn.execute(f"SELECT * FROM products {where} ORDER BY name", params).fetchall()


def _add_batch(conn, product_id, qty, batch_number="", expiry_date=None, purchase_id=None):
    qty = float(qty)
    if qty <= 0:
        return
    if expiry_date:
        datetime.strptime(str(expiry_date), "%Y-%m-%d")
    if not batch_number:
        batch_number = f"LOT-{datetime.now().strftime('%Y%m%d%H%M%S')}"
    conn.execute("""INSERT INTO product_batches(product_id,batch_number,expiry_date,quantity_received,quantity_remaining,purchase_id)
                    VALUES(?,?,?,?,?,?)""", (int(product_id), str(batch_number), expiry_date, qty, qty, purchase_id))


def _consume_batches(conn, product_id, qty, allow_expired=False):
    """Consume tracked stock FEFO. Undated opening stock is used after dated batches."""
    qty = float(qty)
    today = datetime.now().strftime("%Y-%m-%d")
    # Reconcile only legacy/untracked positive stock, never silently create stock.
    tracked = conn.execute("SELECT COALESCE(SUM(quantity_remaining),0) FROM product_batches WHERE product_id=?", (product_id,)).fetchone()[0]
    physical = conn.execute("SELECT stock FROM products WHERE id=?", (product_id,)).fetchone()[0]
    gap = max(0.0, float(physical) - float(tracked))
    if gap > 1e-9:
        _add_batch(conn, product_id, gap, f"UNTRACKED-{product_id}")
    clauses = "product_id=? AND quantity_remaining>0"
    params = [product_id]
    if not allow_expired:
        clauses += " AND (expiry_date IS NULL OR expiry_date>=?)"
        params.append(today)
    rows = conn.execute(f"SELECT id,quantity_remaining FROM product_batches WHERE {clauses} ORDER BY CASE WHEN expiry_date IS NULL THEN 1 ELSE 0 END, expiry_date, id", params).fetchall()
    available = sum(float(r["quantity_remaining"]) for r in rows)
    if available + 1e-9 < qty:
        raise ValueError("Not enough unexpired batch stock. Check the expiry/batch list before selling.")
    remaining = qty
    for row in rows:
        take = min(remaining, float(row["quantity_remaining"]))
        conn.execute("UPDATE product_batches SET quantity_remaining=quantity_remaining-? WHERE id=?", (take, row["id"]))
        remaining -= take
        if remaining <= 1e-9:
            break


def _validate_tax_rate(rate):
    rate = float(rate)
    if not isfinite(rate) or rate < 0 or rate >= 100:
        raise ValueError("Tax rate must be between 0 and 99.99 percent.")
    return round(rate, 2)


def save_product(product_id, barcode, name, category, cost_price, price, stock, image_path, username, scale_code=None, base_unit="piece", tax_rate=None):
    """tax_rate is a percentage included in the selling price; None keeps the current rate (or the store default for new products)."""
    if network.enabled():
        payload = {"tax_rate": tax_rate, "barcode": barcode, "scale_code": scale_code, "base_unit": base_unit, "name": name, "category": category, "cost_price": float(cost_price), "price": float(price), "stock": float(stock), "image": network.image_payload(image_path), "username": username}
        method = "PUT" if product_id is not None else "POST"
        path = f"/products/{int(product_id)}" if product_id is not None else "/products"
        result = network.request(method, path, json_data=payload)
        return int(result["id"])
    name = name.strip()
    barcode = barcode.strip() or None
    scale_code = str(scale_code or "").strip() or None
    base_unit = str(base_unit or "piece").strip()[:24] or "piece"
    if scale_code is not None and (len(scale_code) != 5 or not scale_code.isdigit()):
        raise ValueError("Scale PLU must contain exactly five digits (example: 00123).")
    if not name:
        raise ValueError("Product name is required.")
    if min(float(cost_price), float(price), float(stock)) < 0:
        raise ValueError("Price and stock values cannot be negative.")
    if tax_rate is not None:
        tax_rate = _validate_tax_rate(tax_rate)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if barcode and conn.execute("SELECT 1 FROM product_units WHERE barcode=? LIMIT 1", (barcode,)).fetchone():
            raise ValueError("This barcode is already assigned to a package unit.")
        if product_id is None:
            if tax_rate is None:
                default = conn.execute("SELECT value FROM settings WHERE key='default_tax_rate'").fetchone()
                tax_rate = _validate_tax_rate(default[0] if default and default[0] else 0)
            cur = conn.execute("""INSERT INTO products(barcode,scale_code,base_unit,name,category,cost_price,price,stock,image_path,tax_rate)
                                  VALUES(?,?,?,?,?,?,?,?,?,?)""", (barcode, scale_code, base_unit, name, category.strip(), cost_price, price, stock, image_path, tax_rate))
            new_id = cur.lastrowid
            if stock:
                _add_batch(conn, new_id, stock, f"OPENING-{new_id}")
                conn.execute("INSERT INTO stock_movements(product_id,product_name,movement_type,quantity,note,username) VALUES(?,?,?,?,?,?)",
                             (new_id, name, "INITIAL", stock, "Initial stock", username))
        else:
            old = conn.execute("SELECT * FROM products WHERE id=?", (product_id,)).fetchone()
            if not old:
                raise ValueError("Product not found.")
            if str(old["base_unit"] or "piece").casefold() != base_unit.casefold():
                if conn.execute("SELECT 1 FROM product_units WHERE product_id=? LIMIT 1", (product_id,)).fetchone():
                    raise ValueError("Remove or update this product's package conversions before changing its base stock unit.")
            delta = float(stock) - float(old["stock"])
            if delta < -1e-9:
                _consume_batches(conn, product_id, -delta, allow_expired=True)
            if tax_rate is None:
                tax_rate = old["tax_rate"]
            conn.execute("""UPDATE products SET barcode=?,scale_code=?,base_unit=?,name=?,category=?,cost_price=?,price=?,stock=?,image_path=?,tax_rate=?,updated_at=CURRENT_TIMESTAMP
                            WHERE id=?""", (barcode, scale_code, base_unit, name, category.strip(), cost_price, price, stock, image_path, tax_rate, product_id))
            if abs(delta) > 1e-9:
                if delta > 0:
                    _add_batch(conn, product_id, delta, f"ADJUST-{datetime.now().strftime('%Y%m%d%H%M%S')}")
                conn.execute("INSERT INTO stock_movements(product_id,product_name,movement_type,quantity,note,username) VALUES(?,?,?,?,?,?)",
                             (product_id, name, "ADMIN_EDIT", delta, "Stock updated in product form", username))
            new_id = product_id
        return new_id


def delete_product(product_id):
    if network.enabled():
        network.request("DELETE", f"/products/{int(product_id)}")
        return
    with connect() as conn:
        # Keep historical sale references; disable instead of deleting rows used by past sales.
        conn.execute("UPDATE products SET active=0,updated_at=CURRENT_TIMESTAMP WHERE id=?", (product_id,))


def list_promotions():
    if network.enabled():
        return network.request("GET", "/promotions")
    with connect() as conn:
        return [dict(row) for row in conn.execute("""
            SELECT pr.*, p.name AS product_name FROM promotions pr
            JOIN products p ON p.id=pr.product_id WHERE pr.active=1 ORDER BY pr.id DESC
        """)]


def save_promotion(offer, username, promotion_id=None):
    if network.enabled():
        path = "/promotions" if promotion_id is None else f"/promotions/{promotion_id}"
        return network.request("POST" if promotion_id is None else "PUT", path, json_data=offer)
    rule = validate_offer(offer)
    fields = ("product_id", "name", "starts_on", "ends_on", "kind", "value",
              "bundle_qty", "coupon", "members_only")
    values = tuple(rule[field] for field in fields)
    with connect() as conn:
        if not conn.execute("SELECT 1 FROM products WHERE id=? AND active=1", (rule["product_id"],)).fetchone():
            raise ValueError("Select an active product.")
        if promotion_id is None:
            promotion_id = conn.execute("""
                INSERT INTO promotions(product_id,name,starts_on,ends_on,kind,value,bundle_qty,coupon,members_only)
                VALUES(?,?,?,?,?,?,?,?,?)
            """, values).lastrowid
        else:
            updated = conn.execute("""
                UPDATE promotions SET product_id=?,name=?,starts_on=?,ends_on=?,kind=?,value=?,
                    bundle_qty=?,coupon=?,members_only=? WHERE id=? AND active=1
            """, (*values, promotion_id))
            if updated.rowcount != 1:
                raise ValueError("Promotion is unavailable.")
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)",
                     (username, "PROMOTION_SAVE", f"Promotion #{promotion_id}: {rule['name']}"))
        return promotion_id


def deactivate_promotion(promotion_id, username):
    if network.enabled():
        return network.request("DELETE", f"/promotions/{promotion_id}")
    with connect() as conn:
        conn.execute("UPDATE promotions SET active=0 WHERE id=?", (promotion_id,))
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)",
                     (username, "PROMOTION_DISABLE", f"Promotion #{promotion_id}"))


def _validate_override_price(price):
    price = float(price)
    if not isfinite(price) or price < 0 or price != round(price, 2):
        raise ValueError("Enter a nonnegative override price in cents.")
    return price


def approve_price_override(cashier, product_id, quantity, unit_price, reason, approver, password, *, regular_price):
    if network.enabled():
        result = network.request("POST", "/checkout/price-approvals", json_data={
            "product_id": product_id, "quantity": quantity, "unit_price": unit_price,
            "reason": reason, "approver": approver, "password": password, "regular_price": regular_price,
        })
        return result["approval_token"]
    unit_price = _validate_override_price(unit_price)
    quantity = float(quantity)
    reason = reason.strip()
    if not isfinite(quantity) or quantity <= 0:
        raise ValueError("Enter a positive line quantity.")
    if not reason or len(reason) > 250:
        raise ValueError("Enter a reason of 1 to 250 characters.")
    supervisor = _verify_supervisor(cashier, approver, password)
    token = secrets.token_urlsafe(32)
    token_hash = _approval_hash(token)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _require_open_business_day(conn)
        operator = conn.execute("SELECT 1 FROM users WHERE username=? AND role='cashier' AND active=1",
                                (cashier,)).fetchone()
        product = conn.execute("SELECT price, stock FROM products WHERE id=? AND active=1", (product_id,)).fetchone()
        if not operator or not product or product["stock"] + 1e-9 < quantity:
            raise ValueError("The cashier or requested cart line is no longer available.")
        if float(regular_price) != product["price"]:
            raise ValueError("The regular price has changed. Scan the product again before requesting approval.")
        conn.execute("""
            INSERT INTO price_override_approvals(token_hash,cashier,approver,product_id,quantity,
                regular_price,unit_price,reason,expires_at)
            VALUES(?,?,?,?,?,?,?,?,datetime('now','+10 minutes'))
        """, (token_hash, cashier, supervisor, product_id, quantity, product["price"], unit_price, reason))
    return token


def _verify_supervisor(cashier, approver, password):
    supervisor = verify_login(approver, password)
    if not supervisor or supervisor["role"] not in MANAGER_ROLES or supervisor["username"] == cashier:
        raise ValueError("Approval requires a different active administrator or supervisor.")
    return supervisor["username"]


def _approval_hash(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _get_override_approval(conn, token, cashier, product_id, quantity, regular_price, unit_price):
    if not isinstance(token, str) or not 1 <= len(token) <= 128:
        raise ValueError("Only an administrator or supervisor can change a price without approval.")
    row = conn.execute("""
        SELECT a.id,a.approver,a.reason FROM price_override_approvals a
        JOIN users u ON u.username=a.approver AND u.active=1 AND u.role IN ('admin','supervisor')
        JOIN users cashier_user ON cashier_user.username=a.cashier AND cashier_user.active=1
            AND cashier_user.role='cashier'
        WHERE a.token_hash=? AND a.cashier=? AND a.product_id=? AND a.quantity=?
          AND a.regular_price=? AND a.unit_price=? AND a.sale_id IS NULL AND a.expires_at>CURRENT_TIMESTAMP
    """, (_approval_hash(token), cashier, product_id, quantity, regular_price, unit_price)).fetchone()
    if not row:
        raise ValueError("Supervisor approval expired, was already used, or no longer matches this line.")
    return row


def _quote_sale(conn, cart, customer_id, coupon, cashier):
    coupon = coupon.strip().upper()
    if customer_id is not None and not conn.execute("SELECT 1 FROM customers WHERE id=?", (customer_id,)).fetchone():
        raise ValueError("Selected customer was not found.")
    manager = any(item.get("override_price") is not None for item in cart) and conn.execute(
        "SELECT role FROM users WHERE username=? AND role IN ('admin','supervisor') AND active=1", (cashier,)
    ).fetchone()
    admin = bool(manager)
    approvals = {}
    today = datetime.now().date().isoformat()
    normalized = []
    coupon_matches = False
    for item in cart:
        qty = float(item["qty"])
        if not isfinite(qty) or qty <= 0:
            raise ValueError("Sale quantities must be finite and greater than zero.")
        product_id = int(item["product_id"])
        row = conn.execute("SELECT * FROM products WHERE id=? AND active=1", (product_id,)).fetchone()
        if not row:
            raise ValueError("A product in the cart is no longer available.")
        if float(row["stock"]) + 1e-9 < qty:
            raise ValueError(f"Insufficient stock for {row['name']}.")
        price = float(row["price"])
        quoted_price = float(item.get("price", price))
        if not isfinite(quoted_price) or abs(quoted_price - price) > 0.005:
            raise ValueError(f"The price for {row['name']} has changed. Scan the product again.")
        override = item.get("override_price")
        if override is not None:
            override = _validate_override_price(override)
            total, adjustment = line_total(qty, override), (
                "Supervisor price override" if manager and manager["role"] == "supervisor" else "Admin price override")
            if not admin:
                approval = _get_override_approval(conn, item.get("override_approval"), cashier,
                                                  product_id, qty, price, override)
                if approval["id"] in approvals:
                    raise ValueError("A supervisor approval can apply to only one cart line.")
                approvals[approval["id"]] = (approval, row["name"], qty, price, override)
                adjustment = "Supervisor-approved price override"
        else:
            offers = conn.execute("""
                SELECT * FROM promotions WHERE product_id=? AND active=1
                AND starts_on<=? AND ends_on>=? AND (members_only=0 OR ? IS NOT NULL)
                AND (coupon='' OR coupon=?) ORDER BY id
            """, (product_id, today, today, customer_id, coupon)).fetchall()
            coupon_matches |= bool(coupon and any(offer["coupon"] == coupon for offer in offers))
            total, adjustment = best_offer(qty, price, offers)
        receipt_unit = "kg" if item.get("unit") == "kg" and row["scale_code"] else row["base_unit"]
        rate = float(row["tax_rate"] or 0)
        normalized.append({"receipt_unit": receipt_unit, "product_id": product_id, "name": row["name"], "barcode": row["barcode"] or "",
                           "qty": qty, "price": price, "cost_price": float(row["cost_price"]),
                           "line_total": total, "adjustment": adjustment,
                           "tax_rate": rate, "tax_amount": tax_included(total, rate)})
    if cart and coupon and not coupon_matches:
        raise ValueError("This coupon does not apply to the selected customer or cart.")
    quote = {"lines": normalized, "total": sale_total(item["line_total"] for item in normalized),
             "tax_total": sale_total(item["tax_amount"] for item in normalized), "taxes": tax_summary(normalized)}
    return quote, approvals



def quote_sale(cart, cashier, customer_id=None, coupon=""):
    if network.enabled():
        return network.request("POST", "/checkout/quote", json_data={
            "cart": cart, "cashier": cashier, "customer_id": customer_id, "coupon": coupon,
        })
    with connect() as conn:
        conn.execute("BEGIN")
        return _quote_sale(conn, cart, customer_id, coupon, cashier)[0]


def save_held_sale(hold_id, cart, cashier, customer_id=None, coupon="", note="", revision=0):
    if network.enabled():
        return network.request("PUT", f"/held-sales/{hold_id}", json_data={
            "cart": cart, "customer_id": customer_id, "coupon": coupon, "note": note, "revision": revision,
        })
    if not hold_id or len(hold_id) > 64 or not cart:
        raise ValueError("Add an item before holding the sale.")
    if len(note) > 120:
        raise ValueError("Use a reference of at most 120 characters.")
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        _require_open_business_day(conn)
        lines = []
        for item in cart:
            quantity = float(item["qty"])
            if not isfinite(quantity) or quantity <= 0:
                raise ValueError("Held quantities must be positive and finite.")
            product = conn.execute("SELECT * FROM products WHERE id=? AND active=1", (int(item["product_id"]),)).fetchone()
            if not product:
                raise ValueError("A product in this cart is unavailable.")
            lines.append({"product_id": product["id"], "qty": quantity, "name": product["name"],
                          "unit": "kg" if item.get("unit") == "kg" and product["scale_code"] else "",
                          "price": product["price"]})
        if customer_id is not None and not conn.execute("SELECT 1 FROM customers WHERE id=?", (customer_id,)).fetchone():
            raise ValueError("Selected customer was not found.")
        payload = json.dumps({"cart": lines, "customer_id": customer_id, "coupon": coupon.strip(),
                              "note": note.strip()}, allow_nan=False, sort_keys=True)
        existing = conn.execute("SELECT * FROM held_sales WHERE id=?", (hold_id,)).fetchone()
        if existing:
            if existing["cashier"] != cashier or existing["sale_id"] is not None:
                raise ValueError("This held sale is unavailable.")
            if existing["revision"] == revision + 1 and existing["payload"] == payload:
                return {"id": hold_id, "revision": existing["revision"]}
            if existing["revision"] != revision:
                raise ValueError("This held sale changed on another register. Resume it again.")
            conn.execute("UPDATE held_sales SET payload=?,revision=revision+1,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                         (payload, hold_id))
        else:
            if revision != 0:
                raise ValueError("This held sale is unavailable.")
            conn.execute("INSERT INTO held_sales(id,cashier,payload) VALUES(?,?,?)", (hold_id,cashier,payload))
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)",
                     (cashier, "SALE_HOLD", f"Held cart {hold_id}; {note.strip()}"))
        return {"id": hold_id, "revision": revision + 1}


def list_held_sales(cashier):
    if network.enabled():
        return network.request("GET", "/held-sales")
    with connect() as conn:
        rows = conn.execute("SELECT * FROM held_sales WHERE cashier=? AND sale_id IS NULL ORDER BY updated_at DESC,id", (cashier,)).fetchall()
    result = []
    for row in rows:
        payload = json.loads(row["payload"])
        result.append({"id": row["id"], "revision": row["revision"], "note": payload["note"],
                       "updated_at": row["updated_at"], "line_count": len(payload["cart"])})
    return result


def resume_held_sale(hold_id, cashier):
    if network.enabled():
        result = network.request("GET", f"/held-sales/{hold_id}")
        result["cart"] = network.localize_products(result["cart"])
        return result
    with connect() as conn:
        conn.execute("BEGIN")
        _require_open_business_day(conn)
        row = conn.execute("SELECT * FROM held_sales WHERE id=? AND cashier=? AND sale_id IS NULL", (hold_id,cashier)).fetchone()
        if not row:
            raise ValueError("This held sale is unavailable or was already completed.")
        payload = json.loads(row["payload"])
        restored = []
        for line in payload["cart"]:
            product = conn.execute("SELECT * FROM products WHERE id=? AND active=1", (line["product_id"],)).fetchone()
            if not product:
                raise ValueError(f"{line['name']} is unavailable. Ask an administrator to reactivate it before resuming.")
            restored.append({"product_id": product["id"], "name": product["name"], "qty": line["qty"],
                             "barcode": product["barcode"] or "", "price": product["price"],
                             "stock": product["stock"], "base_unit": product["base_unit"], "unit": line["unit"],
                             "image_path": product["image_path"]})
        return {**payload, "id": hold_id, "revision": row["revision"], "cart": restored}


def _point_value(conn):
    row = conn.execute("SELECT value FROM settings WHERE key='loyalty_point_value'").fetchone()
    try:
        value = float(row[0]) if row else 0.01
    except (TypeError, ValueError):
        value = 0.01
    return value if isfinite(value) and value > 0 else 0.01


def loyalty_quote(customer_id, total):
    """How many of a customer's points can pay for a sale of `total`."""
    if network.enabled():
        return network.request("GET", "/loyalty/quote", params={"customer_id": int(customer_id), "total": float(total)})
    with connect() as conn:
        row = conn.execute("SELECT points FROM customers WHERE id=?", (int(customer_id),)).fetchone()
        if not row:
            raise ValueError("Selected customer was not found.")
        rate = _point_value(conn)
    points = int(row["points"])
    max_points = max(0, min(points, int((to_decimal(total) / to_decimal(rate)).to_integral_value(rounding="ROUND_FLOOR"))))
    return {"points": points, "point_value": rate, "max_points": max_points,
            "max_value": round_money(to_decimal(max_points) * to_decimal(rate))}


def _redeem_points(conn, customer_id, points, total):
    """Validate points spent on a sale; returns (points, money value)."""
    points = int(points or 0)
    if points < 0:
        raise ValueError("Points to spend cannot be negative.")
    if not points:
        return 0, 0.0
    if customer_id is None:
        raise ValueError("Select a registered customer to pay with loyalty points.")
    row = conn.execute("SELECT points FROM customers WHERE id=?", (customer_id,)).fetchone()
    if not row:
        raise ValueError("Selected customer was not found.")
    if points > int(row["points"]):
        raise ValueError(f"This customer only has {int(row['points'])} points.")
    value = round_money(to_decimal(points) * to_decimal(_point_value(conn)))
    if value > total + 1e-9:
        raise ValueError("Those points are worth more than the sale total. Use fewer points.")
    return points, value


def _split_refund(conn, sale_id, gross):
    """Split a refund between money and the loyalty points that paid for part of the sale.
    Returns (money refund, points given back, money value of those points)."""
    sale = conn.execute("SELECT total, points_redeemed, points_value FROM sales WHERE id=?", (sale_id,)).fetchone()
    if not sale or not sale["points_value"] or not sale["total"]:
        return gross, 0, 0.0
    points_part = round_money(to_decimal(gross) * to_decimal(sale["points_value"]) / to_decimal(sale["total"]))
    rate = to_decimal(sale["points_value"]) / to_decimal(sale["points_redeemed"])
    points_back = int((to_decimal(points_part) / rate).to_integral_value(rounding="ROUND_HALF_UP"))
    return round_money(to_decimal(gross) - to_decimal(points_part)), points_back, points_part


def create_sale(cart, payment_method, cashier, amount_tendered=0.0, customer_id=None, coupon="", expected_lines=None, require_shift=False, held_sale_id=None, held_revision=None, points_redeemed=0):
    """points_redeemed: loyalty points the customer spends; they pay part of the total, like a tender."""
    if network.enabled():
        result = network.request("POST", "/sales", json_data={"cart": cart, "payment_method": payment_method, "cashier": cashier, "amount_tendered": amount_tendered, "customer_id": customer_id, "coupon": coupon, "expected_lines": expected_lines, "held_sale_id": held_sale_id, "held_revision": held_revision, "points_redeemed": int(points_redeemed or 0)})
        return int(result["sale_id"]), float(result["total"]), float(result["change_due"])
    if not cart:
        raise ValueError("The cart is empty.")
    if payment_method not in PAYMENT_METHODS:
        raise ValueError("Select a valid payment method: Cash, Card or Other.")
    amount_tendered = float(amount_tendered or 0)
    if not isfinite(amount_tendered) or amount_tendered < 0:
        raise ValueError("Enter a finite, nonnegative amount tendered.")
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        timestamp = _require_open_business_day(conn)
        if held_sale_id is not None:
            held = conn.execute("SELECT * FROM held_sales WHERE id=? AND cashier=? AND sale_id IS NULL",
                                (held_sale_id, cashier)).fetchone()
            if not held or held["revision"] != held_revision:
                raise ValueError("The held cart was changed or completed on another register. Resume it again.")
        active_shift = conn.execute("SELECT id FROM cash_shifts WHERE cashier=? AND status='OPEN' ORDER BY id DESC LIMIT 1", (cashier,)).fetchone()
        if require_shift and not active_shift:
            raise ValueError("Open a cash shift before completing sales.")
        shift_id = active_shift["id"] if active_shift else None
        customer_id = customer_id if customer_id is not None else (cart[0].get("customer_id") if cart else None)
        quote, approvals = _quote_sale(conn, cart, customer_id, coupon, cashier)
        normalized, total = quote["lines"], quote["total"]
        if expected_lines is None and any(line["adjustment"] for line in normalized):
            raise ValueError("Refresh checkout pricing before completing a sale with a price adjustment.")
        if expected_lines is not None and expected_lines != [line["line_total"] for line in normalized]:
            raise ValueError("Checkout pricing changed. Review the updated totals and try again.")
        points_redeemed, points_value = _redeem_points(conn, customer_id, points_redeemed, total)
        due = round_money(to_decimal(total) - to_decimal(points_value))
        change_due = max(0.0, round_money(to_decimal(amount_tendered) - to_decimal(due))) if payment_method == "Cash" else 0.0
        if payment_method == "Cash" and amount_tendered + 1e-9 < due:
            raise ValueError("Cash received is less than the amount due." if points_redeemed else "Cash received is less than the sale total.")
        settings = dict(conn.execute("SELECT key,value FROM settings WHERE key IN ('store_name','currency','tax_id','store_address')").fetchall())
        cur = conn.execute("""INSERT INTO sales(total,payment_method,currency,cashier,amount_tendered,change_due,customer_id,shift_id,created_at,
                                  receipt_store,tax_total,receipt_tax_id,receipt_address,points_redeemed,points_value) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                           (_c(total), payment_method, settings.get("currency") or "USD", cashier, _c(amount_tendered), _c(change_due), customer_id, shift_id, timestamp,
                            settings.get("store_name") or "Retail POS", _c(quote["tax_total"]), settings.get("tax_id", ""), settings.get("store_address", ""),
                            points_redeemed, _c(points_value)))
        sale_id = cur.lastrowid
        if held_sale_id is not None:
            conn.execute("UPDATE held_sales SET sale_id=? WHERE id=?", (sale_id,held_sale_id))
        for item in normalized:
            pid, qty = item["product_id"], item["qty"]
            _consume_batches(conn, pid, qty, allow_expired=False)
            updated = conn.execute("UPDATE products SET stock=stock-? WHERE id=? AND stock>=? AND active=1", (qty, pid, qty))
            if updated.rowcount != 1:
                raise ValueError(f"Insufficient stock for {item['name']}.")
            conn.execute("INSERT INTO sale_items(sale_id,product_id,product_name,barcode,quantity,unit_price,line_total,cost_price,price_adjustment,receipt_unit,tax_rate,tax_amount) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                         (sale_id, pid, item["name"], item["barcode"], qty, item["price"], _c(item["line_total"]), item["cost_price"], item["adjustment"], item["receipt_unit"], item["tax_rate"], _c(item["tax_amount"])))
            conn.execute("INSERT INTO stock_movements(product_id,product_name,movement_type,quantity,note,username) VALUES(?,?,?,?,?,?)",
                         (pid, item["name"], "SALE", -qty, f"Sale #{sale_id}", cashier))
        for approval_id, (approval, product_name, qty, price, override) in approvals.items():
            conn.execute("UPDATE price_override_approvals SET sale_id=?, used_at=? WHERE id=?",
                         (sale_id, timestamp, approval_id))
            difference = round(line_total(qty, override) - line_total(qty, price), 2)
            details = (f"Sale #{sale_id}; approved by {approval['approver']}; {qty:g} × {product_name}; "
                       f"unit ${price:.2f} to ${override:.2f}; line change ${difference:+.2f}; {approval['reason']}")
            conn.execute("INSERT INTO activity_log(username,action,details,created_at) VALUES(?,?,?,?)",
                         (cashier, "PRICE_OVERRIDE_APPROVED", details, timestamp))
        if customer_id:
            # Points are earned only on the part paid in money.
            conn.execute("UPDATE customers SET points=points-?+? WHERE id=?", (points_redeemed, int(due), customer_id))
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)", (cashier, "SALE", f"Sale #{sale_id}; total ${total:.2f}"))
        return sale_id, total, change_due


def adjust_stock(product_id, quantity, note, username):
    if network.enabled():
        network.request("POST", f"/inventory/{int(product_id)}/adjust", json_data={"quantity": quantity, "note": note, "username": username})
        return
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT name,stock,active FROM products WHERE id=?", (product_id,)).fetchone()
        if not row or not row["active"]:
            raise ValueError("Product not found or inactive.")
        new_stock = float(row["stock"]) + float(quantity)
        if new_stock < 0:
            raise ValueError("Stock cannot become negative.")
        if float(quantity) < 0:
            _consume_batches(conn, product_id, -float(quantity), allow_expired=True)
        conn.execute("UPDATE products SET stock=?,updated_at=CURRENT_TIMESTAMP WHERE id=?", (new_stock, product_id))
        if float(quantity) > 0:
            _add_batch(conn, product_id, float(quantity), f"ADJUST-{datetime.now().strftime('%Y%m%d%H%M%S')}")
        conn.execute("INSERT INTO stock_movements(product_id,product_name,movement_type,quantity,note,username) VALUES(?,?,?,?,?,?)",
                     (product_id, row["name"], "ADJUSTMENT", quantity, note, username))


def dashboard_data(low_stock_threshold=5, cashier=None):
    """Today's totals and recent sales; with cashier, only that cashier's sales (the server decides this itself)."""
    if network.enabled():
        r = network.request("GET", "/dashboard", params={"low_stock_threshold": int(low_stock_threshold)})
        return r["today_sales"], r["transactions"], r["products"], r["low"], r["recent"]
    mine, params = ("AND cashier=?", (cashier,)) if cashier else ("", ())
    with connect() as conn:
        today_sales = conn.execute(f"SELECT COALESCE(SUM(total),0)/100.0 FROM sales WHERE date(created_at,'localtime')=date('now','localtime') {mine}", params).fetchone()[0]
        transactions = conn.execute(f"SELECT COUNT(*) FROM sales WHERE date(created_at,'localtime')=date('now','localtime') {mine}", params).fetchone()[0]
        products = conn.execute("SELECT COUNT(*) FROM products WHERE active=1").fetchone()[0]
        low = conn.execute("SELECT COUNT(*) FROM products WHERE active=1 AND stock<=?", (low_stock_threshold,)).fetchone()[0]
        recent = conn.execute(f"SELECT id,created_at,payment_method,total,cashier FROM sales WHERE 1=1 {mine} ORDER BY id DESC LIMIT 10", params).fetchall()
    return today_sales, transactions, products, low, recent


def list_product_batches(days=30):
    if network.enabled():
        return network.request("GET", "/batches", params={"days": int(days)})
    with connect() as conn:
        return conn.execute("""SELECT b.*,p.name AS product_name,p.barcode,p.cost_price,
            CAST(julianday(b.expiry_date)-julianday(date('now','localtime')) AS INTEGER) AS days_left
            FROM product_batches b JOIN products p ON p.id=b.product_id
            WHERE b.quantity_remaining>0 AND b.expiry_date IS NOT NULL
              AND date(b.expiry_date)<=date('now','localtime',?)
            ORDER BY date(b.expiry_date),p.name""", (f"+{int(days)} days",)).fetchall()


def writeoff_batch(batch_id, quantity, reason, username):
    if network.enabled():
        network.request("POST", f"/batches/{int(batch_id)}/writeoff", json_data={"quantity": quantity, "reason": reason, "username": username})
        return
    quantity = float(quantity)
    if quantity <= 0:
        raise ValueError("Write-off quantity must be greater than zero.")
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        batch = conn.execute("SELECT b.*,p.name FROM product_batches b JOIN products p ON p.id=b.product_id WHERE b.id=?", (batch_id,)).fetchone()
        if not batch or float(batch["quantity_remaining"]) + 1e-9 < quantity:
            raise ValueError("Batch not found or quantity exceeds remaining batch stock.")
        product = conn.execute("SELECT stock FROM products WHERE id=?", (batch["product_id"],)).fetchone()
        if not product or float(product["stock"]) + 1e-9 < quantity:
            raise ValueError("Product stock is inconsistent; refresh and review inventory.")
        conn.execute("UPDATE product_batches SET quantity_remaining=quantity_remaining-? WHERE id=?", (quantity, batch_id))
        conn.execute("UPDATE products SET stock=stock-?,updated_at=CURRENT_TIMESTAMP WHERE id=?", (quantity, batch["product_id"]))
        conn.execute("INSERT INTO stock_movements(product_id,product_name,movement_type,quantity,note,username) VALUES(?,?,?,?,?,?)",
                     (batch["product_id"], batch["name"], "WRITE_OFF", -quantity, reason, username))
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)", (username, "BATCH_WRITE_OFF", f"Batch {batch['batch_number']} · qty {quantity:g} · {reason}"))


def admin_dashboard_data(low_stock_threshold=5):
    if network.enabled():
        return network.request("GET", "/dashboard/admin", params={"low_stock_threshold": int(low_stock_threshold)})
    today = datetime.now().strftime("%Y-%m-%d")
    with connect() as conn:
        sales = conn.execute("SELECT COALESCE(SUM(total),0)/100.0 FROM sales WHERE date(created_at,'localtime')=date('now','localtime')").fetchone()[0]
        transactions = conn.execute("SELECT COUNT(*) FROM sales WHERE date(created_at,'localtime')=date('now','localtime')").fetchone()[0]
        refunds = conn.execute("SELECT COALESCE(SUM(refund_total+points_refund_value),0)/100.0 FROM returns WHERE date(created_at,'localtime')=date('now','localtime')").fetchone()[0]
        cogs = conn.execute("SELECT COALESCE(SUM(si.quantity*si.cost_price),0) FROM sale_items si JOIN sales s ON s.id=si.sale_id WHERE date(s.created_at,'localtime')=date('now','localtime')").fetchone()[0]
        returned_cost = conn.execute("SELECT COALESCE(SUM(ri.quantity*ri.cost_at_sale),0) FROM return_items ri JOIN returns r ON r.id=ri.return_id WHERE ri.restocked=1 AND date(r.created_at,'localtime')=date('now','localtime')").fetchone()[0]
        products = conn.execute("SELECT COUNT(*) FROM products WHERE active=1").fetchone()[0]
        low = conn.execute("SELECT COUNT(*) FROM products WHERE active=1 AND stock<=?", (low_stock_threshold,)).fetchone()[0]
        stock_value = conn.execute("SELECT COALESCE(SUM(stock*cost_price),0) FROM products WHERE active=1").fetchone()[0]
        expiring = conn.execute("SELECT COUNT(*) FROM product_batches WHERE quantity_remaining>0 AND expiry_date IS NOT NULL AND date(expiry_date)<=date('now','localtime','+30 days')").fetchone()[0]
        supplier_balance = conn.execute("""SELECT COALESCE(SUM(p.total-p.paid_amount),0)/100.0 FROM purchases p""").fetchone()[0] - conn.execute("SELECT COALESCE(SUM(amount),0)/100.0 FROM supplier_payments").fetchone()[0]
        recent = conn.execute("SELECT id,created_at,payment_method,total,cashier FROM sales ORDER BY id DESC LIMIT 8").fetchall()
        low_rows = conn.execute("SELECT id,barcode,name,stock FROM products WHERE active=1 AND stock<=? ORDER BY stock,name LIMIT 10", (low_stock_threshold,)).fetchall()
        expiring_rows = conn.execute("""SELECT b.id,b.batch_number,b.expiry_date,b.quantity_remaining,p.name AS product_name,
                    CAST(julianday(b.expiry_date)-julianday(date('now','localtime')) AS INTEGER) AS days_left
                    FROM product_batches b JOIN products p ON p.id=b.product_id
                    WHERE b.quantity_remaining>0 AND b.expiry_date IS NOT NULL AND date(b.expiry_date)<=date('now','localtime','+30 days')
                    ORDER BY date(b.expiry_date) LIMIT 10""").fetchall()
        top = conn.execute("""SELECT product_name,SUM(quantity) AS qty,SUM(line_total)/100.0 AS revenue
                    FROM sale_items si JOIN sales s ON s.id=si.sale_id
                    WHERE date(s.created_at,'localtime')>=date('now','localtime','-30 days')
                    GROUP BY product_name ORDER BY qty DESC LIMIT 8""").fetchall()
        daily = conn.execute("""SELECT date(created_at,'localtime') AS day,COALESCE(SUM(total),0)/100.0 AS total
                    FROM sales WHERE date(created_at,'localtime')>=date('now','localtime','-6 days')
                    GROUP BY date(created_at,'localtime') ORDER BY day""").fetchall()
    net_sales = float(sales) - float(refunds)
    gross_profit = net_sales - (float(cogs) - float(returned_cost))
    return {"today_sales": float(sales), "transactions": int(transactions), "products": int(products),
            "low_stock": int(low), "gross_profit_today": round(gross_profit, 2), "stock_value": float(stock_value),
            "expiring_batches": int(expiring), "supplier_balance": round(float(supplier_balance), 2),
            "recent": [dict(x) for x in recent], "low_rows": [dict(x) for x in low_rows],
            "expiring_rows": [dict(x) for x in expiring_rows], "top_products": [dict(x) for x in top],
            "daily_sales": [dict(x) for x in daily]}


def list_sales(limit=None):
    if network.enabled():
        return network.request("GET", "/sales", params={"limit": limit or 0})
    sql = "SELECT id,created_at,payment_method,total,cashier,amount_tendered,change_due FROM sales ORDER BY id DESC"
    if limit:
        sql += " LIMIT ?"
        params = (int(limit),)
    else:
        params = ()
    with connect() as conn:
        return conn.execute(sql, params).fetchall()


def sale_items(sale_id):
    if network.enabled():
        return network.request("GET", f"/sales/{int(sale_id)}/items")
    with connect() as conn:
        return conn.execute("SELECT * FROM sale_items WHERE sale_id=? ORDER BY id", (sale_id,)).fetchall()


def backup_database(destination):
    destination = Path(destination).resolve()
    if destination == Path(DB_PATH).resolve():
        raise ValueError("Choose a backup file outside the live database.")
    temporary = destination.with_name(f".{destination.name}.{secrets.token_hex(8)}.partial")
    try:
        if network.enabled():
            temporary.write_bytes(network.request("GET", "/backup", raw=True, timeout=120))
        else:
            source = connect()
            target = None
            try:
                target = sqlite3.connect(temporary)
                source.backup(target)
            finally:
                if target is not None:
                    target.close()
                source.close()
        verify_backup(temporary)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def backup_status():
    if network.enabled():
        return network.request("GET", "/backups/status")
    with connect() as conn:
        latest = conn.execute("SELECT * FROM backup_runs ORDER BY id DESC LIMIT 1").fetchone()
        success = conn.execute(
            "SELECT * FROM backup_runs WHERE status='VERIFIED' ORDER BY verified_at DESC,id DESC LIMIT 1"
        ).fetchone()
    result = {"latest": dict(latest) if latest else None, "last_success": dict(success) if success else None}
    if result["last_success"]:
        result["last_success"]["available"] = Path(result["last_success"]["path"]).is_file()
    return result


def run_verified_backup(reason, username, z_report_id=None):
    if network.enabled():
        if reason != "manual":
            raise ValueError("Automatic host backups are started by the host.")
        return network.request("POST", "/backups/run", timeout=120)
    folder = Path(DB_PATH).parent / "backups"
    destination = folder / f"retail_pos_auto_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(6)}.db"
    with connect() as conn:
        run_id = conn.execute(
            "INSERT INTO backup_runs(reason,username,z_report_id,path) VALUES(?,?,?,?)",
            (reason, username, z_report_id, str(destination)),
        ).lastrowid
    try:
        folder.mkdir(parents=True, exist_ok=True)
        backup_database(destination)
        with connect() as conn:
            conn.execute("UPDATE backup_runs SET status='VERIFIED',verified_at=CURRENT_TIMESTAMP WHERE id=?", (run_id,))
            conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)",
                         (username, "BACKUP_VERIFIED", f"{reason}; backup #{run_id}; restored copy verified"))
    except Exception as exc:
        with connect() as conn:
            conn.execute("UPDATE backup_runs SET status='FAILED',error=? WHERE id=?", (str(exc), run_id))
            conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)",
                         (username, "BACKUP_FAILED", f"{reason}; {exc}"))
        return {"ok": False, "error": str(exc)}
    # Preserve the existing 30-file automatic-backup retention policy.
    try:
        files = sorted(folder.glob("retail_pos_auto_*.db"), key=lambda item: item.stat().st_mtime, reverse=True)
        for old in files[30:]:
            old.unlink(missing_ok=True)
    except OSError:
        pass
    return {"ok": True, "path": str(destination)}


def maybe_startup_backup(username):
    if network.enabled():
        return network.request("POST", "/backups/startup", timeout=120)
    if get_setting("auto_backup_enabled", "1") != "1":
        return {"ok": True, "skipped": True}
    with connect() as conn:
        latest = conn.execute("SELECT status FROM backup_runs ORDER BY id DESC LIMIT 1").fetchone()
        candidates = conn.execute(
            "SELECT path FROM backup_runs WHERE status='VERIFIED' AND date(verified_at,'localtime')=date('now','localtime')"
        ).fetchall()
    already = any(Path(row["path"]).is_file() for row in candidates)
    if already and latest and latest["status"] == "VERIFIED":
        return {"ok": True, "skipped": True}
    return run_verified_backup("startup", username)


def restore_database(source_path):
    if network.enabled():
        raise RuntimeError("For a central deployment, stop the POS server and restore the database on the server computer.")
    if Path(source_path).resolve() == Path(DB_PATH).resolve():
        raise ValueError("Select a separate database backup file.")
    with restored_copy(source_path, Path(DB_PATH).parent) as restored:
        source = sqlite3.connect(restored)
        target = None
        try:
            target = connect()
            source.backup(target)
        finally:
            if target is not None:
                target.close()
            source.close()
    initialize()
    with connect() as conn:
        conn.execute(
            """INSERT INTO backup_runs(reason,username,path,status,verified_at)
               VALUES('restore','',?,'VERIFIED',CURRENT_TIMESTAMP)""",
            (str(Path(source_path).resolve()),),
        )


def list_inventory(query=""):
    if network.enabled():
        return network.request("GET", "/inventory", params={"q": query})
    with connect() as conn:
        return conn.execute("SELECT id,barcode,name,stock,price,updated_at FROM products WHERE active=1 AND (name LIKE ? OR barcode LIKE ?) ORDER BY name",
                            (f"%{query}%", f"%{query}%")).fetchall()


def get_user(user_id):
    if network.enabled():
        return network.request("GET", f"/users/{int(user_id)}")
    with connect() as conn:
        return conn.execute("SELECT * FROM users WHERE id=?", (user_id,)).fetchone()


def create_customer(name, phone="", email=""):
    if network.enabled():
        return network.request("POST", "/customers", json_data={"name": name, "phone": phone, "email": email})["id"]
    if not name.strip():
        raise ValueError("Customer name is required.")
    with connect() as conn:
        cur = conn.execute("INSERT INTO customers(name,phone,email) VALUES(?,?,?)", (name.strip(), phone.strip(), email.strip()))
        return cur.lastrowid


def list_customers(query=""):
    if network.enabled():
        return network.request("GET", "/customers", params={"q": query})
    with connect() as conn:
        return conn.execute("SELECT * FROM customers WHERE name LIKE ? OR phone LIKE ? ORDER BY name", (f"%{query}%", f"%{query}%")).fetchall()


def create_supplier(name, contact_name="", phone="", email="", address=""):
    if network.enabled():
        return network.request("POST", "/suppliers", json_data={"name": name, "contact_name": contact_name, "phone": phone, "email": email, "address": address})["id"]
    if not name.strip():
        raise ValueError("Supplier name is required.")
    with connect() as conn:
        cur = conn.execute("INSERT INTO suppliers(name,contact_name,phone,email,address) VALUES(?,?,?,?,?)",
                           (name.strip(), contact_name.strip(), phone.strip(), email.strip(), address.strip()))
        return cur.lastrowid


def list_suppliers():
    if network.enabled():
        return network.request("GET", "/suppliers")
    with connect() as conn:
        return conn.execute("""SELECT s.*,
            (COALESCE((SELECT SUM(p.total-p.paid_amount) FROM purchases p WHERE p.supplier_id=s.id),0)
            - COALESCE((SELECT SUM(sp.amount) FROM supplier_payments sp WHERE sp.supplier_id=s.id),0))/100.0 AS balance
            FROM suppliers s ORDER BY s.name""").fetchall()


def receive_purchase(supplier_id, lines, username, paid_amount=0.0, delivery_note=""):
    delivery_note = str(delivery_note or "").strip()[:40]
    if network.enabled():
        if delivery_note:  # supervisors receive delivery notes; plain purchases stay administrator-only
            r = network.request("POST", "/delivery-notes", json_data={"supplier_id": supplier_id, "lines": lines, "delivery_note": delivery_note})
        else:
            r = network.request("POST", "/purchases", json_data={"supplier_id": supplier_id, "lines": lines, "username": username, "paid_amount": paid_amount})
        return int(r["purchase_id"]), float(r["total"])
    if not lines:
        raise ValueError("Add at least one product to the purchase.")
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        supplier = conn.execute("SELECT * FROM suppliers WHERE id=?", (supplier_id,)).fetchone()
        if not supplier:
            raise ValueError("Supplier not found.")
        if delivery_note and conn.execute("SELECT 1 FROM purchases WHERE supplier_id=? AND lower(delivery_note)=lower(?)",
                                          (supplier_id, delivery_note)).fetchone():
            raise ValueError(f"Delivery note {delivery_note} from {supplier['name']} was already received.")
        total = 0.0
        normalized = []
        for line in lines:
            product = conn.execute("SELECT id,name FROM products WHERE id=? AND active=1", (int(line["product_id"]),)).fetchone()
            entered_qty, entered_cost = float(line["quantity"]), float(line["unit_cost"])
            unit_id = line.get("unit_id")
            unit_name = str(line.get("unit_name") or "").strip()
            factor = 1.0
            if unit_id:
                unit_row = conn.execute("SELECT unit_name,conversion_factor FROM product_units WHERE id=? AND product_id=?", (int(unit_id), int(line["product_id"]))).fetchone()
                if not unit_row:
                    raise ValueError("Purchase packaging unit was not found for this product.")
                factor = float(unit_row["conversion_factor"]); unit_name = unit_row["unit_name"]
            else:
                unit_name = unit_name or "base unit"
            qty, cost = entered_qty * factor, entered_cost / factor
            expiry_date = str(line.get("expiry_date") or "").strip() or None
            batch_number = str(line.get("batch_number") or "").strip()
            if expiry_date:
                try: datetime.strptime(expiry_date, "%Y-%m-%d")
                except ValueError: raise ValueError("Expiry date must use YYYY-MM-DD format.")
            if not product or qty <= 0 or cost < 0:
                raise ValueError("Purchase line contains an invalid product, quantity or cost.")
            total += qty * cost
            normalized.append((product, qty, cost, expiry_date, batch_number, entered_qty, entered_cost, unit_name, factor))
        paid_amount = float(paid_amount or 0)
        if paid_amount < 0 or paid_amount > total + 1e-9:
            raise ValueError("The amount paid must be between zero and the purchase total.")
        cur = conn.execute("INSERT INTO purchases(supplier_id,supplier_name,total,paid_amount,created_by,delivery_note) VALUES(?,?,?,?,?,?)",
                           (supplier_id, supplier["name"], _c(total), _c(paid_amount), username, delivery_note))
        purchase_id = cur.lastrowid
        for product, qty, cost, expiry_date, batch_number, entered_qty, entered_cost, unit_name, factor in normalized:
            conn.execute("INSERT INTO purchase_items(purchase_id,product_id,product_name,quantity,unit_cost,line_total) VALUES(?,?,?,?,?,?)",
                         (purchase_id, product["id"], product["name"] + (f" ({entered_qty:g} {unit_name})" if factor != 1 else ""), qty, cost, _c(entered_qty*entered_cost)))
            conn.execute("UPDATE products SET stock=stock+?,cost_price=?,updated_at=CURRENT_TIMESTAMP WHERE id=?", (qty, cost, product["id"]))
            _add_batch(conn, product["id"], qty, batch_number or f"PO{purchase_id}-{product['id']}", expiry_date, purchase_id)
            conn.execute("INSERT INTO stock_movements(product_id,product_name,movement_type,quantity,note,username) VALUES(?,?,?,?,?,?)",
                         (product["id"], product["name"], "PURCHASE", qty, f"Purchase #{purchase_id}", username))
        details = f"Purchase #{purchase_id}; total ${total:.2f}" + (f"; delivery note {delivery_note}" if delivery_note else "")
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)", (username, "PURCHASE", details))
        return purchase_id, round(total, 2)


def record_supplier_payment(supplier_id, amount, note, username):
    if network.enabled():
        return network.request("POST", f"/suppliers/{int(supplier_id)}/payments", json_data={"amount": amount, "note": note, "username": username})["id"]
    amount = float(amount)
    if amount <= 0:
        raise ValueError("Payment amount must be greater than zero.")
    with connect() as conn:
        supplier = conn.execute("SELECT id FROM suppliers WHERE id=?", (supplier_id,)).fetchone()
        if not supplier:
            raise ValueError("Supplier not found.")
        balance = conn.execute("SELECT (COALESCE((SELECT SUM(total-paid_amount) FROM purchases WHERE supplier_id=?),0)-COALESCE((SELECT SUM(amount) FROM supplier_payments WHERE supplier_id=?),0))/100.0", (supplier_id, supplier_id)).fetchone()[0]
        if amount > float(balance) + 1e-9:
            raise ValueError(f"Payment exceeds outstanding supplier balance ({balance:.2f}).")
        cur = conn.execute("INSERT INTO supplier_payments(supplier_id,amount,note,paid_by) VALUES(?,?,?,?)", (supplier_id, _c(amount), note, username))
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)", (username, "SUPPLIER_PAYMENT", f"Supplier #{supplier_id}; ${amount:.2f}"))
        return cur.lastrowid


def list_purchases(limit=200):
    if network.enabled():
        return network.request("GET", "/purchases", params={"limit": limit})
    with connect() as conn:
        return conn.execute("SELECT * FROM purchases ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()


def supplier_names():
    """Supplier ids and names only, for the delivery-note screen (supervisors cannot see supplier accounts)."""
    if network.enabled():
        return network.request("GET", "/delivery-notes/suppliers")
    with connect() as conn:
        return [{"id": row["id"], "name": row["name"]} for row in conn.execute("SELECT id,name FROM suppliers ORDER BY id")]


def list_delivery_notes(limit=100):
    if network.enabled():
        return network.request("GET", "/delivery-notes", params={"limit": limit})
    with connect() as conn:
        return conn.execute("""SELECT p.id,p.supplier_name,p.delivery_note,p.total,p.created_by,p.created_at,
                                      datetime(p.created_at,'localtime') AS received_at,
                                      (SELECT COUNT(*) FROM purchase_items i WHERE i.purchase_id=p.id) AS line_count
                               FROM purchases p WHERE p.delivery_note<>'' ORDER BY p.id DESC LIMIT ?""", (int(limit),)).fetchall()


def _business_clock(conn):
    return conn.execute("SELECT CURRENT_TIMESTAMP, date('now','localtime')").fetchone()


def _require_open_business_day(conn):
    timestamp, business_date = _business_clock(conn)
    if conn.execute("SELECT 1 FROM z_reports WHERE business_date=?", (business_date,)).fetchone():
        raise ValueError(f"The store day {business_date} is closed. Sales and register activity resume on the next local calendar day.")
    return timestamp


def _z_report(conn, business_date, today):
    stored = conn.execute("SELECT id, snapshot FROM z_reports WHERE business_date=?", (business_date,)).fetchone()
    if stored:
        return {**json.loads(stored["snapshot"]), "id": stored["id"], "is_current_day": business_date == today}
    tender_rows = conn.execute("""
        SELECT method, SUM(sale_count) AS sale_count, ROUND(SUM(sales)/100.0,2) AS sales,
            SUM(refund_count) AS refund_count, ROUND(SUM(refunds)/100.0,2) AS refunds
        FROM (
            SELECT payment_method AS method, COUNT(*) AS sale_count, SUM(total-points_value) AS sales,
                0 AS refund_count, 0 AS refunds
            FROM sales WHERE date(created_at,'localtime')=? GROUP BY payment_method
            UNION ALL
            SELECT refund_method, 0, 0, COUNT(*), SUM(refund_total)
            FROM returns WHERE date(created_at,'localtime')=? GROUP BY refund_method
            UNION ALL
            SELECT 'Loyalty points', 0, SUM(points_value), 0, 0
            FROM sales WHERE date(created_at,'localtime')=? AND points_value>0 HAVING COUNT(*)>0
            UNION ALL
            SELECT 'Loyalty points', 0, 0, 0, SUM(points_refund_value)
            FROM returns WHERE date(created_at,'localtime')=? AND points_refund_value>0 HAVING COUNT(*)>0
        ) GROUP BY method ORDER BY method
    """, (business_date, business_date, business_date, business_date)).fetchall()
    movements = dict(conn.execute("""
        SELECT movement_type, ROUND(SUM(amount)/100.0,2) FROM cash_movements
        WHERE date(created_at,'localtime')=? GROUP BY movement_type
    """, (business_date,)).fetchall())
    shifts = conn.execute("""
        SELECT id, cashier, date(opened_at,'localtime') AS opened_on, opening_cash, expected_cash,
            counted_cash, variance FROM cash_shifts
        WHERE status='CLOSED' AND date(closed_at,'localtime')=? ORDER BY id
    """, (business_date,)).fetchall()
    open_shifts = conn.execute("""
        SELECT id, cashier FROM cash_shifts WHERE status='OPEN' AND date(opened_at,'localtime')<=? ORDER BY id
    """, (business_date,)).fetchall()
    gross_sales = sale_total(row["sales"] for row in tender_rows)
    refunds = sale_total(row["refunds"] for row in tender_rows)
    unassigned = conn.execute("""
        SELECT COUNT(*) FROM sales WHERE shift_id IS NULL AND payment_method='Cash'
        AND date(created_at,'localtime')=?
    """, (business_date,)).fetchone()[0]
    store = conn.execute("SELECT value FROM settings WHERE key='store_name'").fetchone()
    overrides = conn.execute("""
        SELECT action, username, details FROM activity_log
        WHERE action IN ('PRICE_OVERRIDE_APPROVED', 'REFUND_APPROVED')
            AND date(created_at,'localtime')=? ORDER BY id
    """, (business_date,)).fetchall()
    tax_rows = conn.execute("""
        SELECT rate, ROUND(SUM(sales_gross)/100.0,2) AS sales_gross, ROUND(SUM(sales_tax)/100.0,2) AS sales_tax,
            ROUND(SUM(refund_gross)/100.0,2) AS refund_gross, ROUND(SUM(refund_tax)/100.0,2) AS refund_tax
        FROM (
            SELECT si.tax_rate AS rate, si.line_total AS sales_gross, si.tax_amount AS sales_tax, 0 AS refund_gross, 0 AS refund_tax
            FROM sale_items si JOIN sales s ON s.id=si.sale_id WHERE date(s.created_at,'localtime')=?
            UNION ALL
            SELECT si.tax_rate, 0, 0, ri.quantity*ri.refund_price*100, ri.tax_amount
            FROM return_items ri JOIN returns r ON r.id=ri.return_id JOIN sale_items si ON si.id=ri.sale_item_id
            WHERE date(r.created_at,'localtime')=?
        ) WHERE rate>0 GROUP BY rate ORDER BY rate
    """, (business_date, business_date)).fetchall()
    taxes = [{"rate": float(row["rate"]), "sales_gross": row["sales_gross"], "sales_tax": row["sales_tax"],
              "refund_gross": row["refund_gross"], "refund_tax": row["refund_tax"],
              "net_tax": round_money(to_decimal(row["sales_tax"]) - to_decimal(row["refund_tax"]))} for row in tax_rows]
    drawer_opens = conn.execute("SELECT COUNT(*) FROM drawer_openings WHERE date(created_at,'localtime')=?",
                                (business_date,)).fetchone()[0]
    return {
        "drawer_opens": int(drawer_opens),
        "taxes": taxes, "tax_total": sale_total(row["net_tax"] for row in taxes),
        "id": None, "business_date": business_date, "store": store[0] if store else "Retail POS",
        "closed_at": None, "closed_by": None, "payments": [dict(row) for row in tender_rows],
        "sale_count": sum(row["sale_count"] for row in tender_rows),
        "refund_count": sum(row["refund_count"] for row in tender_rows),
        "gross_sales": gross_sales, "refunds": refunds, "net_sales": round(gross_sales - refunds, 2),
        "cash_in": movements.get("CASH_IN", 0), "cash_out": movements.get("CASH_OUT", 0),
        "shifts": [dict(row) for row in shifts], "open_shifts": [dict(row) for row in open_shifts],
        "cash_sales_without_shift": unassigned, "is_current_day": business_date == today,
        "approved_overrides": [{"username": row["username"], "details": row["details"]}
                               for row in overrides if row["action"] == "PRICE_OVERRIDE_APPROVED"],
        "approved_refunds": [{"username": row["username"], "details": row["details"]}
                             for row in overrides if row["action"] == "REFUND_APPROVED"],
    }


def get_z_report(business_date=""):
    if network.enabled():
        return network.request("GET", "/z-report", params={"business_date": business_date})
    with connect() as conn:
        conn.execute("BEGIN")
        _, today = _business_clock(conn)
        selected = date.fromisoformat(business_date).isoformat() if business_date else today
        if selected > today:
            raise ValueError("Select today or an earlier business date.")
        return _z_report(conn, selected, today)


def close_business_day(business_date, username):
    if network.enabled():
        return network.request("POST", "/z-report/close", json_data={"business_date": business_date}, timeout=120)
    selected = date.fromisoformat(business_date).isoformat()
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        timestamp, today = _business_clock(conn)
        if selected > today:
            raise ValueError("A future business day cannot be closed.")
        report = _z_report(conn, selected, today)
        if report["id"] is not None:
            return report
        if report["open_shifts"]:
            raise ValueError("Close every open cash shift for this day before finalizing the Z report.")
        report["closed_at"] = timestamp
        report["closed_by"] = username
        cur = conn.execute("INSERT INTO z_reports(business_date,snapshot) VALUES(?,?)",
                           (selected, json.dumps(report, allow_nan=False)))
        report["id"] = cur.lastrowid
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)",
                     (username, "DAY_CLOSE", f"Z report #{report['id']}; {selected}"))
    if get_setting("auto_backup_enabled", "1") == "1":
        run_verified_backup("day_close", username, report["id"])
    return report


def active_shift(cashier):
    if network.enabled():
        return network.request("GET", "/shifts/active", params={"cashier": cashier})
    with connect() as conn:
        return conn.execute("SELECT * FROM cash_shifts WHERE cashier=? AND status='OPEN' ORDER BY id DESC LIMIT 1", (cashier,)).fetchone()


def open_cash_shift(cashier, opening_cash):
    if network.enabled():
        return network.request("POST", "/shifts/open", json_data={"cashier": cashier, "opening_cash": opening_cash})["shift_id"]
    opening_cash = float(opening_cash)
    if not isfinite(opening_cash) or opening_cash < 0:
        raise ValueError("Opening cash cannot be negative.")
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        timestamp = _require_open_business_day(conn)
        existing = conn.execute("SELECT id FROM cash_shifts WHERE cashier=? AND status='OPEN'", (cashier,)).fetchone()
        if existing:
            raise ValueError("This cashier already has an open shift.")
        cur = conn.execute("INSERT INTO cash_shifts(cashier,opening_cash,expected_cash,opened_at) VALUES(?,?,?,?)", (cashier, _c(opening_cash), _c(opening_cash), timestamp))
        shift_id = cur.lastrowid
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)", (cashier, "SHIFT_OPEN", f"Shift #{shift_id}; opening ${opening_cash:.2f}"))
        return shift_id


def cash_movement(cashier, movement_type, amount, note=""):
    if network.enabled():
        return network.request("POST", "/shifts/movement", json_data={"cashier": cashier, "movement_type": movement_type, "amount": amount, "note": note})["shift_id"]
    amount = float(amount)
    if movement_type not in ("CASH_IN", "CASH_OUT") or not isfinite(amount) or amount <= 0:
        raise ValueError("Enter a positive amount and a valid movement type.")
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        timestamp = _require_open_business_day(conn)
        shift = conn.execute("SELECT * FROM cash_shifts WHERE cashier=? AND status='OPEN' ORDER BY id DESC LIMIT 1", (cashier,)).fetchone()
        if not shift:
            raise ValueError("Open a cash shift first.")
        conn.execute("INSERT INTO cash_movements(shift_id,movement_type,amount,note,username,created_at) VALUES(?,?,?,?,?,?)",
                     (shift["id"], movement_type, _c(amount), note, cashier, timestamp))
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)", (cashier, movement_type, f"${amount:.2f}; {note}"))
        return shift["id"]


def cash_shift_summary(shift_id):
    if network.enabled():
        return network.request("GET", f"/shifts/{int(shift_id)}/summary")
    with connect() as conn:
        shift = conn.execute("SELECT * FROM cash_shifts WHERE id=?", (shift_id,)).fetchone()
        if not shift:
            return None
        cash_sales = conn.execute("SELECT COALESCE(SUM(total-points_value),0)/100.0 FROM sales WHERE shift_id=? AND payment_method='Cash'", (shift_id,)).fetchone()[0]
        cash_in = conn.execute("SELECT COALESCE(SUM(amount),0)/100.0 FROM cash_movements WHERE shift_id=? AND movement_type='CASH_IN'", (shift_id,)).fetchone()[0]
        cash_out = conn.execute("SELECT COALESCE(SUM(amount),0)/100.0 FROM cash_movements WHERE shift_id=? AND movement_type='CASH_OUT'", (shift_id,)).fetchone()[0]
        cash_refunds = conn.execute("SELECT COALESCE(SUM(r.refund_total),0)/100.0 FROM returns r WHERE r.shift_id=? AND r.refund_method='Cash'", (shift_id,)).fetchone()[0]
        expected = round(float(shift["opening_cash"])+float(cash_sales)+float(cash_in)-float(cash_out)-float(cash_refunds), 2)
        drawer_opens = conn.execute("SELECT COUNT(*) FROM drawer_openings WHERE shift_id=?", (shift_id,)).fetchone()[0]
        return {"shift": shift, "cash_sales": float(cash_sales), "cash_in": float(cash_in), "cash_out": float(cash_out), "cash_refunds": float(cash_refunds), "expected_cash": expected,
                "drawer_opens": int(drawer_opens)}


def record_drawer_open(cashier, role, reason, approver=None, password=None):
    """Open the drawer with no sale: managers directly, cashiers with a different manager's password."""
    reason = str(reason or "").strip()[:120]
    if network.enabled():
        return network.request("POST", "/drawer/open", json_data={"reason": reason, "approver": approver or "", "password": password or ""})
    if not reason:
        raise ValueError("Enter why the drawer is opened.")
    if role in MANAGER_ROLES:
        approved_by = cashier
    elif approver and password:
        approved_by = _verify_supervisor(cashier, approver, password)
    else:
        raise ValueError("Approval requires a different active administrator or supervisor.")
    shift = active_shift(cashier)
    shift_id = shift["id"] if shift else None
    with connect() as conn:
        conn.execute("INSERT INTO drawer_openings(shift_id,username,approved_by,reason) VALUES(?,?,?,?)",
                     (shift_id, cashier, approved_by, reason))
        details = reason + (f"; approved by {approved_by}" if approved_by != cashier else "")
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)", (cashier, "DRAWER_OPEN", details))
    return {"ok": True, "approved_by": approved_by, "shift_id": shift_id}


def close_cash_shift(cashier, counted_cash):
    if network.enabled():
        return network.request("POST", "/shifts/close", json_data={"cashier": cashier, "counted_cash": counted_cash})
    counted_cash = float(counted_cash)
    if not isfinite(counted_cash) or counted_cash < 0:
        raise ValueError("Counted cash cannot be negative.")
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        timestamp = _require_open_business_day(conn)
        shift = conn.execute("SELECT * FROM cash_shifts WHERE cashier=? AND status='OPEN' ORDER BY id DESC LIMIT 1", (cashier,)).fetchone()
        if not shift:
            raise ValueError("No open shift found.")
        cash_sales = conn.execute("SELECT COALESCE(SUM(total-points_value),0)/100.0 FROM sales WHERE shift_id=? AND payment_method='Cash'", (shift["id"],)).fetchone()[0]
        cash_in = conn.execute("SELECT COALESCE(SUM(amount),0)/100.0 FROM cash_movements WHERE shift_id=? AND movement_type='CASH_IN'", (shift["id"],)).fetchone()[0]
        cash_out = conn.execute("SELECT COALESCE(SUM(amount),0)/100.0 FROM cash_movements WHERE shift_id=? AND movement_type='CASH_OUT'", (shift["id"],)).fetchone()[0]
        refunds = conn.execute("SELECT COALESCE(SUM(r.refund_total),0)/100.0 FROM returns r WHERE r.shift_id=? AND r.refund_method='Cash'", (shift["id"],)).fetchone()[0]
        expected = round(float(shift["opening_cash"])+cash_sales+cash_in-cash_out-refunds, 2)
        variance = round(counted_cash-expected, 2)
        conn.execute("UPDATE cash_shifts SET expected_cash=?,counted_cash=?,variance=?,status='CLOSED',closed_at=? WHERE id=?",
                     (_c(expected), _c(counted_cash), _c(variance), timestamp, shift["id"]))
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)", (cashier, "SHIFT_CLOSE", f"Shift #{shift['id']}; expected ${expected:.2f}; counted ${counted_cash:.2f}; variance ${variance:.2f}"))
        return {"shift_id": shift["id"], "expected_cash": expected, "counted_cash": counted_cash, "variance": variance,
                "cash_sales": float(cash_sales), "cash_in": float(cash_in), "cash_out": float(cash_out), "cash_refunds": float(refunds)}


def list_cash_shifts(limit=200):
    if network.enabled():
        return network.request("GET", "/shifts", params={"limit": limit})
    with connect() as conn:
        return conn.execute("SELECT * FROM cash_shifts ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()


def search_receipts(sale_id=None, business_date="", cashier="", payment_method="", before_id=None, *, cashier_scope=None):
    filters = {"sale_id": sale_id, "business_date": business_date, "cashier": cashier,
               "payment_method": payment_method, "before_id": before_id}
    if network.enabled():
        return network.request("GET", "/receipts", params=filters)
    if any(value is not None and not 0 < value <= 9223372036854775807
           for value in (sale_id, before_id)):
        raise ValueError("Receipt numbers must be positive SQLite integer IDs.")
    if business_date:
        business_date = date.fromisoformat(business_date).isoformat()
    conditions = []
    parameters = []
    for condition, value in (
        ("id=?", sale_id),
        ("date(created_at,'localtime')=?", business_date or None),
        ("cashier=?", cashier_scope if cashier_scope is not None else (cashier.strip() or None)),
        ("payment_method=?", payment_method or None),
        ("id<?", before_id),
    ):
        if value is not None:
            conditions.append(condition)
            parameters.append(value)
    where = "WHERE " + " AND ".join(conditions) if conditions else ""
    with connect() as conn:
        rows = conn.execute(f"""
            SELECT id, created_at, datetime(created_at,'localtime') AS local_time,
                cashier, payment_method, total
            FROM sales {where} ORDER BY id DESC LIMIT 101
        """, parameters).fetchall()
    return {"rows": [dict(row) for row in rows[:100]], "next_before": rows[99]["id"] if len(rows) > 100 else None}


def sale_detail(sale_id, *, cashier_scope=None):
    if network.enabled():
        result = network.request("GET", f"/sales/{int(sale_id)}/detail")
        return result.get("sale"), result.get("items", [])
    with connect() as conn:
        sale = conn.execute(
            "SELECT *, datetime(created_at,'localtime') AS local_time FROM sales WHERE id=? AND (? IS NULL OR cashier=?)",
            (sale_id, cashier_scope, cashier_scope),
        ).fetchone()
        if not sale:
            return None, []
        items = conn.execute("""SELECT si.*,COALESCE((SELECT SUM(ri.quantity) FROM return_items ri WHERE ri.sale_item_id=si.id),0) AS returned_qty
                                FROM sale_items si WHERE si.sale_id=? ORDER BY si.id""", (sale_id,)).fetchall()
        return sale, items


def _return_amount(conn, sale_item_id, quantity, cashier_scope=None):
    if not isfinite(quantity) or quantity <= 0:
        raise ValueError("Return quantity must be finite and greater than zero.")
    item = conn.execute("""
        SELECT si.*,s.id AS original_sale_id,s.shift_id
        FROM sale_items si JOIN sales s ON s.id=si.sale_id
        WHERE si.id=? AND (? IS NULL OR s.cashier=?)
    """, (sale_item_id, cashier_scope, cashier_scope)).fetchone()
    if not item:
        raise ValueError("Sale item not found.")
    already, previously_refunded = conn.execute("""
        SELECT COALESCE(SUM(ri.quantity),0),COALESCE(SUM(r.refund_total+r.points_refund_value),0)/100.0
        FROM return_items ri JOIN returns r ON r.id=ri.return_id WHERE ri.sale_item_id=?
    """, (sale_item_id,)).fetchone()
    remaining = float(item["quantity"]) - float(already)
    if quantity > remaining + 1e-9:
        raise ValueError(f"Only {max(0, remaining):g} unit(s) remain eligible for return.")
    fraction = min(1, (to_decimal(already) + to_decimal(quantity)) / to_decimal(item["quantity"]))
    refund = max(0.0, round_money(to_decimal(round_money(to_decimal(item["line_total"]) * fraction)) - to_decimal(previously_refunded)))
    return item, already, refund


def quote_return(sale_item_id, quantity, *, cashier_scope=None):
    if network.enabled():
        return network.request("GET", "/returns/quote", params={"sale_item_id": sale_item_id, "quantity": quantity})
    with connect() as conn:
        conn.execute("BEGIN")
        _require_open_business_day(conn)
        item, already, gross = _return_amount(conn, sale_item_id, float(quantity), cashier_scope)
        refund, points_back, _ = _split_refund(conn, item["original_sale_id"], gross)
        return {"sale_id": item["original_sale_id"], "product_name": item["product_name"],
                "returned_quantity": already, "refund": refund, "points_back": points_back}


def process_approved_return(sale_item_id, quantity, restock, cashier, reason, refund_method,
                            approver, password, expected_refund, expected_returned_quantity):
    if network.enabled():
        result = network.request("POST", "/returns/approved", json_data={
            "sale_item_id": sale_item_id, "quantity": quantity, "restock": restock, "reason": reason,
            "refund_method": refund_method, "approver": approver, "password": password,
            "expected_refund": expected_refund, "expected_returned_quantity": expected_returned_quantity,
        })
        return int(result["return_id"]), float(result["refund"])
    reason = reason.strip()
    if not reason or len(reason) > 250:
        raise ValueError("Enter a reason of 1 to 250 characters.")
    supervisor = _verify_supervisor(cashier, approver, password)
    return _record_return(sale_item_id, quantity, restock, cashier, reason, refund_method,
                          approver=supervisor, expected=(expected_refund, expected_returned_quantity))


def process_return(sale_item_id, quantity, restock, cashier, reason="", refund_method="Cash"):
    if network.enabled():
        r = network.request("POST", "/returns", json_data={"sale_item_id": sale_item_id, "quantity": quantity, "restock": restock, "cashier": cashier, "reason": reason, "refund_method": refund_method})
        return int(r["return_id"]), float(r["refund"])
    return _record_return(sale_item_id, quantity, restock, cashier, reason, refund_method)


def _record_return(sale_item_id, quantity, restock, cashier, reason, refund_method, *, approver="", expected=None):
    quantity = float(quantity)
    if refund_method not in PAYMENT_METHODS:
        raise ValueError("Select a valid refund method.")
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        timestamp = _require_open_business_day(conn)
        if approver:
            valid_roles = conn.execute("""
                SELECT COUNT(*) FROM users WHERE active=1
                AND ((username=? AND role='cashier') OR (username=? AND role IN ('admin','supervisor')))
            """, (cashier, approver)).fetchone()[0]
            if valid_roles != 2:
                raise ValueError("The cashier or approving administrator or supervisor is unavailable.")
        item, already, gross = _return_amount(conn, sale_item_id, quantity, cashier if approver else None)
        refund, points_back, points_part = _split_refund(conn, item["original_sale_id"], gross)
        if approver and expected != (refund, already):
            raise ValueError("The refundable quantity or amount changed. Review a fresh refund quote.")
        active = conn.execute("SELECT id FROM cash_shifts WHERE cashier=? AND status='OPEN' ORDER BY id DESC LIMIT 1", (cashier,)).fetchone()
        return_shift_id = active["id"] if active else None
        if not approver and return_shift_id is None and item["shift_id"] is not None:
            original_shift = conn.execute("SELECT id FROM cash_shifts WHERE id=? AND status='OPEN'", (item["shift_id"],)).fetchone()
            return_shift_id = original_shift["id"] if original_shift else None
        if refund_method == "Cash" and return_shift_id is None:
            raise ValueError("Open a cash shift before issuing a cash refund.")
        cur = conn.execute("""INSERT INTO returns(sale_id,cashier,shift_id,refund_total,refund_method,reason,created_at,approved_by,
                                  points_restored,points_refund_value) VALUES(?,?,?,?,?,?,?,?,?,?)""",
                           (item["original_sale_id"], cashier, return_shift_id, _c(refund), refund_method, reason, timestamp, approver,
                            points_back, _c(points_part)))
        return_id = cur.lastrowid
        conn.execute("INSERT INTO return_items(return_id,sale_item_id,product_id,product_name,quantity,refund_price,cost_at_sale,restocked,tax_amount) VALUES(?,?,?,?,?,?,?,?,?)",
                     (return_id, sale_item_id, item["product_id"], item["product_name"], quantity, gross / quantity, item["cost_price"], 1 if restock else 0,
                      _c(tax_included(gross, item["tax_rate"] or 0))))
        if restock and item["product_id"] is not None:
            conn.execute("UPDATE products SET stock=stock+?,updated_at=CURRENT_TIMESTAMP WHERE id=?", (quantity, item["product_id"]))
            _add_batch(conn, item["product_id"], quantity, f"RETURN-{return_id}")
            conn.execute("INSERT INTO stock_movements(product_id,product_name,movement_type,quantity,note,username) VALUES(?,?,?,?,?,?)",
                         (item["product_id"], item["product_name"], "RETURN", quantity, f"Return #{return_id}", cashier))
        if item["product_id"]:
            customer = conn.execute("SELECT customer_id FROM sales WHERE id=?", (item["original_sale_id"],)).fetchone()
            if customer and customer["customer_id"]:
                conn.execute("UPDATE customers SET points=MAX(0,points-?+?) WHERE id=?", (int(refund), points_back, customer["customer_id"]))
        details = f"Return #{return_id}; sale #{item['original_sale_id']}; refund ${refund:.2f}"
        if points_back:
            details += f" + {points_back} loyalty points"
        if approver:
            disposition = "restock" if restock else "no restock"
            details += f"; {refund_method}; approved by {approver}; {quantity:g} × {item['product_name']}; {disposition}; {reason}"
        conn.execute("INSERT INTO activity_log(username,action,details,created_at) VALUES(?,?,?,?)",
                     (cashier, "REFUND_APPROVED" if approver else "RETURN", details, timestamp))
        return return_id, refund


def list_returns(limit=200):
    if network.enabled():
        return network.request("GET", "/returns", params={"limit": limit})
    with connect() as conn:
        return conn.execute("SELECT * FROM returns ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()


def add_expense(category, description, amount, username):
    if network.enabled():
        return network.request("POST", "/expenses", json_data={"category": category, "description": description, "amount": amount, "username": username})["id"]
    amount = float(amount)
    if not category.strip() or amount <= 0:
        raise ValueError("Enter an expense category and a positive amount.")
    with connect() as conn:
        cur = conn.execute("INSERT INTO expenses(category,description,amount,created_by) VALUES(?,?,?,?)",
                           (category.strip(), description.strip(), _c(amount), username))
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)", (username, "EXPENSE", f"{category}; ${amount:.2f}"))
        return cur.lastrowid


def list_expenses(limit=500):
    if network.enabled():
        return network.request("GET", "/expenses", params={"limit": limit})
    with connect() as conn:
        return conn.execute("SELECT * FROM expenses ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()


def financial_summary(start_date=None, end_date=None):
    if network.enabled():
        return network.request("GET", "/reports/financial", params={"start_date": start_date or "", "end_date": end_date or ""})
    where = "WHERE date(created_at,'localtime')>=date(?) AND date(created_at,'localtime')<=date(?)" if start_date and end_date else ""
    params = (start_date, end_date) if where else ()
    with connect() as conn:
        gross_sales = conn.execute(f"SELECT COALESCE(SUM(total),0)/100.0 FROM sales {where}", params).fetchone()[0]
        cogs = conn.execute(f"SELECT COALESCE(SUM(si.quantity*si.cost_price),0) FROM sale_items si JOIN sales s ON s.id=si.sale_id {where.replace('created_at','s.created_at') if where else ''}", params).fetchone()[0]
        refunds = conn.execute(f"SELECT COALESCE(SUM(r.refund_total+r.points_refund_value),0)/100.0 FROM returns r JOIN sales s ON s.id=r.sale_id {where.replace('created_at','r.created_at') if where else ''}", params).fetchone()[0]
        returned_cost = conn.execute(f"SELECT COALESCE(SUM(ri.quantity*ri.cost_at_sale),0) FROM return_items ri JOIN returns r ON r.id=ri.return_id JOIN sales s ON s.id=r.sale_id WHERE ri.restocked=1" + (" AND date(r.created_at,'localtime')>=date(?) AND date(r.created_at,'localtime')<=date(?)" if where else ""), params).fetchone()[0]
        expenses = conn.execute(f"SELECT COALESCE(SUM(amount),0)/100.0 FROM expenses {where}", params).fetchone()[0]
    net_sales = round(float(gross_sales)-float(refunds), 2)
    net_cogs = round(float(cogs)-float(returned_cost), 2)
    gross_profit = round(net_sales-net_cogs, 2)
    return {"gross_sales": float(gross_sales), "refunds": float(refunds), "net_sales": net_sales,
            "cost_of_goods": net_cogs, "gross_profit": gross_profit, "expenses": float(expenses),
            "net_profit": round(gross_profit-float(expenses), 2)}


def activity_log(limit=500):
    if network.enabled():
        return network.request("GET", "/activity", params={"limit": limit})
    with connect() as conn:
        return conn.execute("SELECT * FROM activity_log ORDER BY id DESC LIMIT ?", (int(limit),)).fetchall()


# --- Stocktaking and packaging-unit conversions -----------------------------
def list_product_units(product_id):
    if network.enabled():
        return network.request("GET", f"/products/{int(product_id)}/units")
    with connect() as conn:
        return conn.execute("SELECT * FROM product_units WHERE product_id=? ORDER BY conversion_factor,unit_name", (int(product_id),)).fetchall()


def save_product_unit(product_id, unit_name, conversion_factor, barcode="", username=""):
    if network.enabled():
        result = network.request("POST", f"/products/{int(product_id)}/units", json_data={
            "unit_name": unit_name, "conversion_factor": conversion_factor, "barcode": barcode, "username": username
        })
        return int(result["id"])
    unit_name = str(unit_name or "").strip()
    factor = float(conversion_factor)
    barcode = str(barcode or "").strip() or None
    if not unit_name or len(unit_name) > 24:
        raise ValueError("Enter a packaging unit name (maximum 24 characters).")
    if factor <= 0 or factor > 1_000_000 or abs(factor - 1.0) < 1e-9:
        raise ValueError("A packaging conversion must be positive and different from 1.")
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        product = conn.execute("SELECT id,base_unit FROM products WHERE id=? AND active=1", (int(product_id),)).fetchone()
        if not product:
            raise ValueError("Active product not found.")
        if unit_name.casefold() == str(product["base_unit"]).casefold():
            raise ValueError("Packaging unit name must differ from the product base unit.")
        duplicate = conn.execute("SELECT id FROM products WHERE barcode=?", (barcode,)).fetchone() if barcode else None
        if duplicate:
            raise ValueError("This barcode is already assigned to another product.")
        cur = conn.execute("""INSERT INTO product_units(product_id,unit_name,conversion_factor,barcode)
            VALUES(?,?,?,?) ON CONFLICT(product_id,unit_name) DO UPDATE SET
            conversion_factor=excluded.conversion_factor,barcode=excluded.barcode""",
            (int(product_id), unit_name, factor, barcode))
        row = conn.execute("SELECT id FROM product_units WHERE product_id=? AND unit_name=?", (int(product_id), unit_name)).fetchone()
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)", (username, "PACKAGE_UNIT_SAVED", f"Product #{product_id}: 1 {unit_name} = {factor:g} base units"))
        return int(row["id"])


def delete_product_unit(unit_id, username=""):
    if network.enabled():
        network.request("DELETE", f"/product-units/{int(unit_id)}", json_data={"username": username})
        return
    with connect() as conn:
        row = conn.execute("SELECT product_id,unit_name FROM product_units WHERE id=?", (int(unit_id),)).fetchone()
        if not row:
            return
        conn.execute("DELETE FROM product_units WHERE id=?", (int(unit_id),))
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)", (username, "PACKAGE_UNIT_DELETED", f"Product #{row['product_id']}: {row['unit_name']}"))


def create_stocktake(username, notes=""):
    if network.enabled():
        return int(network.request("POST", "/stocktakes", json_data={"username": username, "notes": notes}).get("id"))
    reference = f"ST-{datetime.now().strftime('%Y%m%d-%H%M%S-%f')[:22]}"
    with connect() as conn:
        cur = conn.execute("INSERT INTO stocktake_sessions(reference,notes,created_by) VALUES(?,?,?)", (reference, notes.strip(), username))
        session_id = int(cur.lastrowid)
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)", (username, "STOCKTAKE_CREATED", reference))
        return session_id


def list_stocktakes(limit=100):
    if network.enabled():
        return network.request("GET", "/stocktakes", params={"limit": int(limit)})
    with connect() as conn:
        return conn.execute("""SELECT s.*,COUNT(l.id) AS products_count,
            SUM(CASE WHEN l.counted=1 THEN 1 ELSE 0 END) AS counted_count,
            COALESCE(SUM(CASE WHEN l.counted=1 THEN ABS(l.counted_qty-l.book_qty) ELSE 0 END),0) AS absolute_variance
            FROM stocktake_sessions s LEFT JOIN stocktake_lines l ON l.session_id=s.id
            GROUP BY s.id ORDER BY s.id DESC LIMIT ?""", (int(limit),)).fetchall()


def stocktake_lines(session_id):
    if network.enabled():
        return network.request("GET", f"/stocktakes/{int(session_id)}/lines")
    with connect() as conn:
        return conn.execute("""SELECT l.*,p.name AS product_name,p.barcode,p.base_unit,p.price,
            (l.counted_qty-l.book_qty) AS variance
            FROM stocktake_lines l JOIN products p ON p.id=l.product_id
            WHERE l.session_id=? ORDER BY p.name""", (int(session_id),)).fetchall()


def resolve_stocktake_code(code):
    code = str(code or "").strip()
    if not code:
        return None
    if network.enabled():
        return network.request("GET", "/stocktakes/resolve-code", params={"code": code})
    with connect() as conn:
        row = conn.execute("SELECT id,base_unit,barcode,name FROM products WHERE active=1 AND (barcode=? OR scale_code=?)", (code, code)).fetchone()
        if row:
            return {"product_id": int(row["id"]), "product_name": row["name"], "unit_id": None,
                    "unit_name": row["base_unit"], "conversion_factor": 1.0, "barcode": row["barcode"] or code}
        row = conn.execute("""SELECT p.id AS product_id,p.name AS product_name,u.id AS unit_id,
            u.unit_name,u.conversion_factor,u.barcode
            FROM product_units u JOIN products p ON p.id=u.product_id
            WHERE u.barcode=? AND p.active=1""", (code,)).fetchone()
        return dict(row) if row else None


def record_stocktake_count(session_id, product_id, unit_id, quantity, username, replace=False):
    if network.enabled():
        return network.request("POST", f"/stocktakes/{int(session_id)}/counts", json_data={
            "product_id": int(product_id), "unit_id": unit_id, "quantity": float(quantity),
            "username": username, "replace": bool(replace)
        })
    qty = float(quantity)
    if qty < 0 or qty > 1_000_000_000:
        raise ValueError("Count quantity must be zero or greater.")
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        session = conn.execute("SELECT status FROM stocktake_sessions WHERE id=?", (int(session_id),)).fetchone()
        if not session or session["status"] != "DRAFT":
            raise ValueError("Only a draft stocktake can accept counts.")
        product = conn.execute("SELECT id,name,stock,base_unit,active FROM products WHERE id=?", (int(product_id),)).fetchone()
        if not product or not product["active"]:
            raise ValueError("Active product not found.")
        if unit_id:
            unit = conn.execute("SELECT unit_name,conversion_factor FROM product_units WHERE id=? AND product_id=?", (int(unit_id), int(product_id))).fetchone()
            if not unit:
                raise ValueError("Packaging unit not found for selected product.")
            unit_name, factor = unit["unit_name"], float(unit["conversion_factor"])
        else:
            unit_name, factor = product["base_unit"] or "piece", 1.0
        base_qty = qty * factor
        line = conn.execute("SELECT id,book_qty,counted_qty,counted FROM stocktake_lines WHERE session_id=? AND product_id=?", (int(session_id), int(product_id))).fetchone()
        if line:
            new_count = base_qty if replace else float(line["counted_qty"]) + base_qty
            conn.execute("UPDATE stocktake_lines SET book_qty=?,counted_qty=?,counted=1,last_counted_by=?,updated_at=CURRENT_TIMESTAMP WHERE id=?", (float(product["stock"]) if replace else float(line["book_qty"]), new_count, username, line["id"]))
        else:
            new_count = base_qty
            conn.execute("INSERT INTO stocktake_lines(session_id,product_id,book_qty,counted_qty,counted,last_counted_by) VALUES(?,?,?,?,1,?)",
                         (int(session_id), int(product_id), float(product["stock"]), new_count, username))
        conn.execute("INSERT INTO stocktake_count_entries(session_id,product_id,entered_qty,unit_name,conversion_factor,base_qty,barcode,username) VALUES(?,?,?,?,?,?,?,?)",
                     (int(session_id), int(product_id), qty, unit_name, factor, base_qty, "", username))
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)", (username, "STOCKTAKE_COUNT", f"Session #{session_id}; {product['name']}: {qty:g} {unit_name} ({base_qty:g} base units)"))
        return {"product_id": int(product_id), "counted_qty": new_count, "unit_name": unit_name, "base_unit": product["base_unit"]}


def approve_stocktake(session_id, username):
    if network.enabled():
        return network.request("POST", f"/stocktakes/{int(session_id)}/approve", json_data={"username": username})
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        session = conn.execute("SELECT * FROM stocktake_sessions WHERE id=?", (int(session_id),)).fetchone()
        if not session or session["status"] != "DRAFT":
            raise ValueError("Only a draft stocktake can be approved.")
        lines = conn.execute("""SELECT l.*,p.name,p.stock,p.active FROM stocktake_lines l
            JOIN products p ON p.id=l.product_id WHERE l.session_id=? AND l.counted=1""", (int(session_id),)).fetchall()
        if not lines:
            raise ValueError("Count at least one product before approval.")
        # Never apply stale counts: any product movement since count requires recounting it.
        inactive = [r["name"] for r in lines if not r["active"]]
        if inactive:
            raise ValueError("Products were deactivated after counting: " + ", ".join(inactive[:8]))
        changed = [r["name"] for r in lines if abs(float(r["stock"])-float(r["book_qty"])) > 1e-8]
        if changed:
            raise ValueError("Stock changed after counting for: " + ", ".join(changed[:8]) + ". Recount these products before approval.")
        for row in lines:
            counted = float(row["counted_qty"])
            book = float(row["book_qty"])
            delta = counted - book
            if abs(delta) <= 1e-9:
                continue
            if delta < 0:
                _consume_batches(conn, row["product_id"], -delta, allow_expired=True)
            else:
                _add_batch(conn, row["product_id"], delta, f"ST-{session_id}-{row['product_id']}")
            conn.execute("UPDATE products SET stock=?,updated_at=CURRENT_TIMESTAMP WHERE id=?", (counted, row["product_id"]))
            conn.execute("INSERT INTO stock_movements(product_id,product_name,movement_type,quantity,note,username) VALUES(?,?,?,?,?,?)",
                         (row["product_id"], row["name"], "STOCKTAKE", delta, f"{session['reference']}; physical count {counted:g}; book {book:g}", username))
        conn.execute("UPDATE stocktake_sessions SET status='APPROVED',approved_by=?,approved_at=CURRENT_TIMESTAMP WHERE id=?", (username, int(session_id)))
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)", (username, "STOCKTAKE_APPROVED", f"{session['reference']}; {len(lines)} product(s) counted"))
        return {"session_id": int(session_id), "products_counted": len(lines), "adjusted_products": sum(1 for r in lines if abs(float(r['counted_qty'])-float(r['book_qty']))>1e-9)}


def cancel_stocktake(session_id, username):
    if network.enabled():
        network.request("POST", f"/stocktakes/{int(session_id)}/cancel", json_data={"username": username})
        return
    with connect() as conn:
        cur = conn.execute("UPDATE stocktake_sessions SET status='CANCELLED' WHERE id=? AND status='DRAFT'", (int(session_id),))
        if not cur.rowcount:
            raise ValueError("Only a draft stocktake can be cancelled.")
        conn.execute("INSERT INTO activity_log(username,action,details) VALUES(?,?,?)", (username, "STOCKTAKE_CANCELLED", f"Session #{session_id}"))
