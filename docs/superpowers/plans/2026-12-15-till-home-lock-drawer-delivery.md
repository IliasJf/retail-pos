# Till home screen, lock, no-sale drawer and delivery notes — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a role-aware home screen, till lock, audited no-sale drawer opening and delivery-note receiving to Retail POS 3.6.0.

**Architecture:** Database functions in `pos/database.py` (each with a `network.enabled()` branch calling a new route in `server/api.py`), then Qt screens as mixins in `pos/screens/`, wired into `MainWindow` like the existing screens. The home screen is a new page in the existing page stack; the sidebar stays.

**Tech Stack:** Python 3.12, PySide6, SQLite, FastAPI. Tests: unittest/pytest (`tests/`), offscreen Qt checks (`tests/qt_smoke.py`).

**Spec:** `docs/superpowers/specs/2026-12-15-till-home-lock-drawer-delivery-design.md`

## Global Constraints

- Files are CRLF: edit with `/home/claude/work/crlfsub.py` `apply(path, [(old, new)])`, never `sed` with `$`.
- Every user-visible string goes through `self.t()` / `self._tt()` / `_t()` and gets EN/FR/AR entries in `pos/i18n_extra.py` (`tests/test_translations.py` enforces it).
- Money stays in integer centimes in the database (MONEY columns).
- Manager roles = `db.MANAGER_ROLES` (admin, supervisor). Approval by "a different active administrator or supervisor" uses `db._verify_supervisor`.
- No BIM names, colours or logo anywhere.
- Commits: `git -c user.name=IliasJf -c user.email=IliasJf@users.noreply.github.com commit`, with the Co-Authored-By / Claude-Session trailer; push with `git -c push.negotiate=true push`.
- `VERSION = "3.6.0"` in `pos/version.py` at the end.

## Review Focus

1. Unlocking in central-server mode must not swap the till's session token to the unlocking supervisor (verify_login sets the token) → Task 3 uses a check that issues no token; test asserts `network.set_token` is not called.
2. Wrong unlock passwords must count toward the existing login lockout, so the lock screen cannot be brute-forced → Task 3 test: 5 wrong passwords then the right one is refused while locked.
3. A cashier cannot unlock another cashier's locked till → Task 3 test.
4. A delivery note with a duplicate note number for the same supplier is refused (double receiving doubles stock) → Task 1 test.
5. Opening the drawer with no open shift still records the event (shift_id NULL) and the count still shows on the Z report for that day → Task 2 test.

---

### Task 1: Delivery notes in the database and server

**Files:**
- Modify: `pos/database.py` (schema migration, `receive_purchase`, `list_purchases`)
- Modify: `server/api.py` (purchase body + new list route)
- Test: `tests/test_delivery_notes.py`

**Interfaces:**
- Produces: `receive_purchase(supplier_id, lines, username, paid_amount=0.0, delivery_note="") -> (purchase_id: int, total: float)`; `purchases.delivery_note TEXT NOT NULL DEFAULT ''`; `list_delivery_notes(limit=100) -> list[row]` (purchases with a non-empty note, newest first, columns id, supplier_name, delivery_note, total, created_by, created_at, line_count). Server: `PurchaseBody.delivery_note: str = ""`, `GET /purchases/delivery-notes?limit=` (manager_user).

- [ ] **Step 1: Write failing tests** `test_note_number_is_kept_and_stock_goes_up` (receive 12 of product → stock +12, `list_delivery_notes()[0]["delivery_note"] == "BL-0042"`), `test_same_note_twice_for_same_supplier_is_refused` (`assertRaisesRegex(ValueError, "already received")`), `test_same_number_other_supplier_is_fine`, `test_plain_purchase_has_empty_note`.
- [ ] **Step 2: Run** `python3 -m pytest tests/test_delivery_notes.py -q` → FAIL.
- [ ] **Step 3: Implement.** Add the column via the existing `_columns(conn, table)` migration pattern; strip the note (max 40 chars); check duplicates with `lower(delivery_note)` per `supplier_id` inside the existing `BEGIN IMMEDIATE`; error text `"Delivery note {note} from {supplier} was already received."`. Server: pass the field through; add the list route before any `/purchases/{id}` route.
- [ ] **Step 4: Run** the new tests and the whole suite `python3 -m pytest -q tests` → all pass.
- [ ] **Step 5: Commit** "Keep the delivery note number on purchases".

### Task 2: Open the drawer with no sale

**Files:**
- Modify: `pos/database.py` (table `drawer_openings`, `record_drawer_open`, `cash_shift_summary`, `_z_report`)
- Modify: `server/api.py` (`POST /drawer/open`)
- Test: `tests/test_drawer_open.py`

**Interfaces:**
- Produces: table `drawer_openings(id, shift_id INTEGER NULL, username, approved_by, reason, created_at DEFAULT CURRENT_TIMESTAMP)`; `record_drawer_open(cashier: str, role: str, reason: str, approver=None, password=None) -> {"ok": True, "approved_by": str, "shift_id": int|None}`; `cash_shift_summary(...)["drawer_opens"]: int`; Z report dict key `"drawer_opens": int`. Server body `DrawerOpenBody(reason: str, approver="", password="")`, role taken from the signed-in user.

- [ ] **Step 1: Write failing tests** `test_manager_opens_directly` (approved_by == own name, activity log has `DRAWER_OPEN`), `test_cashier_needs_a_different_manager` (no approver → `ValueError("Approval requires a different active administrator or supervisor.")`; with super1 → approved_by "super1"), `test_reason_required` (blank → `ValueError("Enter why the drawer is opened.")`), `test_counted_in_shift_summary` (2 opens → `drawer_opens == 2`), `test_no_shift_still_on_z_report` (Review Focus 5).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.** Shift = `active_shift(cashier)` id or None. Reason max 120 chars. Log `DRAWER_OPEN` with `"{reason}; approved by {x}"` when approver differs. Z report counts by `date(created_at,'localtime')=business_date`. Stored Z snapshots without the key read as 0 (`.get("drawer_opens", 0)` where displayed).
- [ ] **Step 4: Run** new tests + full suite → pass.
- [ ] **Step 5: Commit** "Record no-sale drawer openings".

### Task 3: Lock and unlock rules

**Files:**
- Modify: `pos/database.py` (`check_password`, `unlock_till`, `log_till_lock`)
- Modify: `server/api.py` (`POST /auth/check`, `POST /till/lock`, `POST /till/unlock`)
- Test: `tests/test_till_lock.py`

**Interfaces:**
- Produces: `check_password(username, password) -> dict|None` (same counting and lockout as `verify_login`, never issues or sets a token; raises ValueError while locked out); `log_till_lock(username) -> None` (activity `TILL_LOCK`); `unlock_till(locked_user: str, username: str, password: str) -> str` returning who unlocked; logs `TILL_UNLOCK` (`"by super1"` when not the locked user). Rules: same user, or any active admin/supervisor; else `ValueError("Only {locked_user} or a supervisor or administrator can unlock this till.")`; wrong password → `ValueError("Wrong password.")`.

- [ ] **Step 1: Write failing tests** `test_same_cashier_unlocks`, `test_supervisor_unlocks_and_is_logged`, `test_other_cashier_cannot_unlock` (Review Focus 3), `test_wrong_passwords_lock_the_account` (5 wrong then right → raises; Review Focus 2), `test_network_check_does_not_change_token` (patch `network.enabled` True, `network.request` returning a user, assert `network.set_token` not called; Review Focus 1).
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.** Factor the shared password/lockout body out of `verify_login` into `_check_credentials(conn, username, password)` used by both; `check_password` network branch calls `POST /auth/check` (returns user, no token). Server route uses the same function and needs `current_user` (only a signed-in till can ask).
- [ ] **Step 4: Run** new tests + full suite → pass.
- [ ] **Step 5: Commit** "Till lock and unlock rules".

### Task 4: Home screen

**Files:**
- Create: `pos/screens/home.py` (`HomeScreen` mixin: `_make_home()`, `refresh_home()`, `home_tiles()`)
- Modify: `pos/main_window.py` (mixin, page `"home"` first in stack and nav, shown after login, `allowed_pages` adds `"home"` for all and `"delivery"` for managers)
- Modify: `pos/theme.py` (`QPushButton#homeTile`: min 150×96, 17px, white, border, number badge)
- Test: `tests/qt_smoke.py` step "home screen"

**Interfaces:**
- Consumes: Task 2/3/6 actions via method names `open_drawer_no_sale()`, `lock_till()`, `show_page("delivery")`.
- Produces: `home_tiles() -> list[tuple[key, label, handler]]` filtered by role. Tiles and order: 1 Sell (`checkout`), 2 Price check (`open_price_check`), 3 Refund (`returns`, managers), 4 Receipt lookup (`open_receipt_lookup`), 5 Delivery notes (`delivery`, managers), 6 Cash management (`cash`), 7 Open drawer (`open_drawer_no_sale`), 8 Lock (`lock_till`), 9 Log out (`logout`). Keys 1–9 trigger the tile; Enter = Sell. The 3.5.0 status line (`till_status`) is reused at the top (move it to a widget both pages can show, or render the same text via `refresh_till_status()` into a second label).

- [ ] **Step 1: Write failing Qt checks**: window opens on home; cashier sees tiles 1,2,4,6,7,8,9 and not Refund/Delivery; supervisor sees all 9; pressing `1` shows checkout; Enter shows checkout; status line text contains "Cashier: cashier9".
- [ ] **Step 2: Run** `QT_QPA_PLATFORM=offscreen python3 tests/qt_smoke.py` → new checks FAIL.
- [ ] **Step 3: Implement** the mixin and wiring; add a "Home" button at the top of the sidebar.
- [ ] **Step 4: Run** Qt checks + pytest → pass. Render at 1366×768 and look at it.
- [ ] **Step 5: Commit** "Home screen with role-aware tiles".

### Task 5: Lock screen

**Files:**
- Create: `pos/screens/lock.py` (`LockOverlay(QWidget)` covering the main window: name, password box, Unlock button, user-name box for a supervisor, error label)
- Modify: `pos/main_window.py` (`lock_till()`, Ctrl+L shortcut, `resizeEvent` keeps overlay full size)
- Test: `tests/qt_smoke.py` step "lock"

**Interfaces:**
- Consumes: `db.log_till_lock`, `db.unlock_till` (Task 3).
- Produces: `MainWindow.lock_till()`, `MainWindow.is_locked() -> bool`.

- [ ] **Step 1: Write failing Qt checks**: Ctrl+L locks (overlay visible, scan box not focusable); cart items still there after unlock; wrong password shows "Wrong password." and stays locked; supervisor name+password unlocks; activity log has TILL_LOCK and TILL_UNLOCK.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.** Overlay grabs keyboard focus; all shortcuts ignored while locked (check `is_locked()` in the shortcut handlers or disable the central widget).
- [ ] **Step 4: Run** Qt checks + pytest → pass.
- [ ] **Step 5: Commit** "Lock the till".

### Task 6: Open-drawer action and delivery-note page

**Files:**
- Create: `pos/screens/delivery.py` (`DeliveryScreen` mixin: `_make_delivery()`, `refresh_delivery()`, `delivery_scan()`, `confirm_delivery()`)
- Modify: `pos/screens/cash.py` (`open_drawer_no_sale()`; also an "Open drawer (no sale)" button on Cash management)
- Modify: `pos/main_window.py` (page `"delivery"`)
- Test: `tests/qt_smoke.py` steps "open drawer" and "delivery note"

**Interfaces:**
- Consumes: `db.record_drawer_open`, `printing.open_cash_drawer`, `db.receive_purchase(..., delivery_note=)`, `db.list_delivery_notes`, `db.find_product_by_barcode`.
- Produces: `open_drawer_no_sale()`; delivery page with supplier combo, note number, scan box (`12*code`), lines table (code, name, quantity, unit cost editable, line total), total, Confirm, Clear, and a past-notes table.

- [ ] **Step 1: Write failing Qt checks**: manager opens drawer after reason prompt (record exists; printer failure message shown but event still recorded); cashier path asks for approval; delivery: scan `12*code` twice → one line qty 24; confirm with note "BL-7" → stock +24 and note in past-notes table; duplicate note shows the error; no suppliers → message "Add a supplier in Suppliers first."
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.** Reason via `QInputDialog.getText`; approval via `SupervisorApprovalDialog`. Record first, then pulse the drawer; show the printing message if it fails. Unit cost defaults to the product's `cost`.
- [ ] **Step 4: Run** Qt checks + pytest → pass.
- [ ] **Step 5: Commit** "Open drawer with no sale; delivery notes".

### Task 7: Translate, document, version

**Files:**
- Modify: `pos/i18n_extra.py`, `pos/version.py` (3.6.0), `README.md`, `Retail_POS/README.md`, `CHANGELOG_SUPERMARKET.md`, `docs/screenshots/home.png` (new)

- [ ] **Step 1:** Add FR/AR for every new string (`/home/claude/work/add_i18n.py`); run `python3 -m pytest -q tests/test_translations.py` → pass.
- [ ] **Step 2:** README sections: Home screen, Lock (Ctrl+L), Open drawer (no sale), Delivery notes; F-key table adds Ctrl+L; screenshot of the home screen as a supervisor.
- [ ] **Step 3:** Full run: `python3 -m pytest -q tests`, `QT_QPA_PLATFORM=offscreen python3 tests/qt_smoke.py`, `python3 main.py --self-test /tmp/st.txt` → all pass.
- [ ] **Step 4:** Commit, push, wait for CI green on Linux and Windows.
