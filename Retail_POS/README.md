# Retail POS — Extended Retail Management Edition

A Windows desktop point-of-sale and store-management application built with Python, PySide6 and SQLite. It supports local single-PC use and a central HTTP server mode for multiple Windows workstations.

## Included features

The desktop interface uses a shared light theme across checkout, management screens, forms and dialogs. Checkout places the cart alongside a dedicated payment panel. The cart hides its barcode column on narrower windows to give product names more space.

### Admin
- Product catalogue with photo upload and optional webcam capture.
- Barcode, 5-digit scale PLU, product name, category, purchase cost, selling price and stock management.
- Deactivate products without deleting historical sales.
- Product promotions with date ranges, percentage discounts, fixed-price bundles, optional coupon codes, and registered-customer eligibility.
- Administrator-only checkout price overrides, recorded on the sale line and receipt.
- Cashier price overrides with in-person administrator approval, a reason, and a record in Activity and the Z report.
- Customer records and loyalty points: customers earn one point per whole amount paid and can spend points at the register (see [Loyalty points](#loyalty-points)).
- Supplier records with outstanding balance calculation.
- Purchase receiving: scan/select existing products, enter quantity and unit cost, receive stock, update product cost and record amount paid to supplier.
- Supplier payments against outstanding balances.
- Inventory adjustment history.
- Stocktaking sessions: barcode-based counts, add-count / exact recount, package-unit selection, variance review, admin approval, stock-movement audit, and stale-count protection (approval is blocked when stock changed after the product was counted).
- Packaging unit conversions: define per-product base units and alternative pack/carton/case units (e.g. 1 carton = 24 pieces), with optional package barcodes. Package barcodes add the converted base quantity at checkout. Purchases can be received by package quantity and package cost while stock and cost are normalized to base units.
- Batch and expiry-date tracking: purchase receiving accepts batch number and expiry date; dashboard highlights batches already expired or expiring within 30 days; an Expiry & Batches page lists 7/30/60/90-day windows and supports reason-coded write-offs.
- FEFO stock rotation: completed sales consume the earliest-dated eligible batch first and block allocation from expired batches. Existing stock is migrated into an undated opening lot during database initialization.
- Expanded administrator dashboard with daily sales, transactions, active products, low-stock SKUs, today's gross profit, inventory value at cost, batches expiring within 30 days, and supplier payables, plus recent sales, low-stock rows, expiry alerts, top products and a seven-day sales trend.
- Returns and refunds by original sale item, with partial-return limits and optional restocking.
- Sales reports and financial summary: gross sales, refunds, net sales, cost of goods sold, gross profit, expenses and net profit.
- Store-wide Z report with a saved daily close, payment breakdown, register reconciliation, and reprinting.
- Expense entry.
- Barcode label printing (Code 128) through the Windows print dialog.
- Admin/cashier account management, daily activity log and store settings.
- Manual backup, daily automatic backup on an administrator launch (if enabled), and local restore.

### Cashier and cash management
- Hold a cart and resume it later from the same cashier account, including after restarting the application.
- Cashier accounts see Dashboard, Cash Register, Cash Management and Settings only. Supervisors also see Returns & Refunds and Sales Reports (see [User roles](#user-roles)).
- USB keyboard-wedge barcode scanner support (configure scanner to send Enter after each code).
- Product name, photo, current selling price and stock-controlled cart row appear after scanning.
- Walk-in or registered customer selection.
- Cash, Card or Other tender selection; cash received and change calculation.
- Receipt preview/printing via the Windows print dialog.
- Receipt lookup and duplicate printing from **Cash Register**. Cashiers see their own sales.
- Cash shift opening float, cash in/out movements, shift closing, expected cash, counted cash and variance.
- Completed sales deduct stock in the same database transaction.

### Multi-computer mode
- Run the central API on one host PC and configure each workstation with the host URL.
- Products, product photos, customers, purchases, sales, returns, shifts, supplier balances, batch/expiry tracking, write-offs and administrator dashboard data are served from the central host database.
- Authenticated bearer sessions and server-side admin-only checks protect management endpoints.
- The central service uses a SQLite database located on the host PC (not a shared network file). SQLite write transactions are serialized on the host. This is suitable as a small-store starting point; consider PostgreSQL/MySQL for higher concurrency or enterprise deployment.
- Clients require the server connection while operating; this version does not include an offline sales queue.

### Languages and currency
- English is the default language.
- Choose English, French, or Arabic from **Settings → Language**. The selection saves immediately.
- French and Arabic are included; Arabic changes the layout direction to right-to-left.
- Currency is USD ($).
- Core screens and new navigation labels are translated. Some detailed prompts/help text in the extended workflows may still appear in English.

---

## User roles

Every account has one of three roles. Create accounts as an administrator in **Users → Create user**; each new person chooses their own password at first sign-in.

| What they can do | Cashier | Supervisor | Administrator |
|---|:---:|:---:|:---:|
| Sell at the Cash Register, hold and resume sales, print receipts | ✓ | ✓ | ✓ |
| Open and close their own cash shift, cash in / cash out | ✓ | ✓ | ✓ |
| Open the drawer with no sale | asks for approval | ✓ | ✓ |
| Lock the till (Ctrl+L) and unlock it | own till | any till | any till |
| Look up receipts and print duplicates | own sales | all sales | all sales |
| Change a price at the register | asks for approval | ✓ | ✓ |
| Refund a sale | asks for approval, own receipts | ✓ | ✓ |
| Approve a cashier's price change or refund (on the cashier's register) | | ✓ | ✓ |
| Returns & Refunds page, Sales Reports, CSV export | | ✓ | ✓ |
| Receive delivery notes (bon de livraison) | | ✓ | ✓ |
| End-of-day Z report and closing the business day | | ✓ | ✓ |
| Close another cashier's shift (central mode) | | ✓ | ✓ |
| Dashboard | own sales today | store sales today | full dashboard with profit, stock value, expiry |
| Products, prices, promotions, stock, stocktaking, expiry, labels | | | ✓ |
| Customers, suppliers, purchases, expenses, profit report | | | ✓ |
| Users, store settings (TVA, currency, scale), backups, activity log | | | ✓ |
| Language and own password (Settings) | ✓ | ✓ | ✓ |

Rules that apply to everyone:

- **Nobody approves their own request.** Approvals need a *different* administrator or supervisor, who types their username and password on the cashier's register. If the owner also sells, give them two accounts: an administrator account for managing and a cashier account for selling.
- Every approval is recorded in the **Activity** log and on the **Z report** with the approver's name, and the receipt shows the price change.
- An approval expires after 10 minutes and covers one cart line.
- A supervisor's own price change shows as *Supervisor price override* on the receipt; an administrator's as *Admin price override*.
- In multi-computer mode the server enforces the same rules, so a register cannot be modified to bypass them.

| Cashier register (only Dashboard, Cash Register, Cash Management, Settings) | Supervisor (adds Returns & Refunds, Delivery notes and Sales Reports) |
|---|---|
| ![Cashier register](../docs/screenshots/cashier-checkout.png) | ![Supervisor reports](../docs/screenshots/supervisor-reports.png) |

A typical small shop: the owner is the **administrator**, the shift leader is a **supervisor**, and the till staff are **cashiers**.

---

## Install with the setup wizard (Windows 10/11)

1. Download `RetailPOS-setup-<version>.exe` from the [latest release](https://github.com/IliasJf/retail-pos/releases/latest).
2. Run it. Windows may show "Windows protected your PC" because the program is not code-signed: choose **More info**, then **Run anyway**.
3. Follow the wizard (English or French). It installs into `%LOCALAPPDATA%\Programs\Retail POS` for the current Windows user, so no administrator password is needed. It adds a Start menu shortcut and, if you tick it, a desktop shortcut.

- **Updating:** run the setup of the newer version. It closes Retail POS if it is open and replaces the program files.
- **Uninstalling:** *Settings → Apps → Retail POS → Uninstall*.
- Installing, updating and uninstalling never touch the store data in `%LOCALAPPDATA%\RetailPOS` (database, backups, product photos).

## Single-computer installation from source (Windows 10/11)

1. Install Python 3.10 or newer from https://www.python.org/downloads/ and enable **Add Python to PATH**.
2. Extract the project ZIP to a writable folder.
3. Double-click `run_pos.bat`, or run these commands in Command Prompt:

```bat
python -m venv .venv
.venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
python main.py
```

Application data is stored in `%LOCALAPPDATA%\RetailPOS` on Windows (database, product images, backups and connection settings). It is kept separate from the program folder so application updates do not normally overwrite store data.

### First login
- Username: `admin`
- Password: `admin123`

The first sign-in asks you to choose a new password before the app opens; the default hint disappears once it is changed. Create cashier and supervisor accounts from **Users** (see [User roles](#user-roles)). Passwords use salted PBKDF2-HMAC-SHA256 hashes.

- Any user can change their own password from **Settings → Change my password**.
- When an administrator resets someone's password, that user must choose a new one at their next sign-in.
- After 5 wrong passwords, an account is locked for 5 minutes. This also applies to administrator approvals entered at a register. The lock is saved in the database, so restarting the app or the server does not clear it; an administrator who resets the user's password lifts it at once.
- In multi-computer mode, sessions end after 8 hours without activity or 24 hours in total. Disabling a user or resetting their password signs them out of every register immediately.

### Tax (TVA) and currency

Selling prices include tax. Give each product a **Tax rate (TVA %)** in the product form: 20, 14, 10, 7 or 0 (or type another rate). New products start with the default rate from **Settings → Default tax rate for new products**; existing products start at 0% until you set them.

- Each sale stores the tax rate and tax amount per line, after any discount. The register shows "incl. tax" under the total.
- Receipts print the store address, the tax ID (ICE) and a breakdown per rate: amount excluding tax (HT) and tax (TVA).
- The Z report lists tax by rate, minus tax on refunds.
- Amounts are calculated with exact decimal arithmetic, rounded half-up to the centime, and stored as whole centimes. Totals, tax, cash shifts and the Z report therefore always add up exactly, however many sales there are. Unit prices and unit costs keep their full precision (a pack of 24 bought for 50 DH costs 2.0833 DH a piece).
- Set **Currency code** (for example MAD), **Currency symbol** (DH) and **Show the symbol after the amount** in Settings. Amounts then show as `12.50 DH`.

### Fast checkout keys

| Key | Action |
|---|---|
| F1 | Go to the scan box |
| F2 | Change the quantity of the selected line |
| F3 | Find a product by name (also opens when you type a name instead of a barcode) |
| F4 | Cash received = exact total |
| F6 | Price check: price, TVA, stock and offers, without adding to the ticket |
| Delete | Remove the selected line |
| F8 / F9 | Hold / resume a sale |
| F12 | Pay: opens the payment step; F12 again (or Enter in cash received) completes the sale |
| Esc | Clear the scan box; in the payment step, back to the ticket |
| F10 | Back to the home screen |
| Ctrl+L | Lock the till |

Type `12*` before a barcode to add 12 at once. Quick cash buttons (Settings → Quick cash buttons, for example `20,50,100,200`) fill in the cash received. Unknown barcodes and stock problems appear under the scan box with a beep instead of a pop-up, so the next scan is never blocked.

### Home screen

After sign-in the till opens on the home screen: one menu for everything, with no separate left-hand menu.

- Ten numbered tiles: **Sell**, **Price check**, **Refund**, **Receipt lookup**, **Delivery notes**, **Cash management**, **Open drawer**, **Lock**, **More** and **Log out**. A cashier does not see Refund or Delivery notes.
- Press a tile's number (1–9, and 0 for the tenth) or tap it. **Enter** goes straight to Sell.
- **More** opens the other pages your role may open, as tiles: Dashboard, Sales Reports, Settings and, for an administrator, Products, Stock, Customers, Suppliers, Users… **Esc** goes back.
- Every page has a top bar with **Home (F10)**, the page name, who is signed in and **Log out**.

![Home screen](../docs/screenshots/home.png)

### Customer display

A second monitor facing the customer, plugged into the till PC. Turn it on in **Settings → This register → Customer display** and pick the monitor (**In a window** lets you try it on one screen).

- When the till is idle it shows the store name and **Welcome**.
- While scanning: the last item in large type (name, quantity × price, line total), the latest lines and the **amount due**.
- While paying: the cash received and the **change**; for a loyalty customer, their first name, their points and what was paid with points. The phone number is never shown.
- After the sale: **Thank you** and the change for a few seconds, then Welcome again. While the till is locked it shows **This till is paused**.
- It follows the till's language, including Arabic right to left. If the chosen monitor is unplugged, the till simply works without it.

![Customer display](../docs/screenshots/customer-display.png)

### Lock the till

**Ctrl+L** or the **Lock** tile covers the screen while you step away; nothing behind it can be clicked or typed into, and the ticket in progress is kept. The cashier who locked it unlocks with their password, or a supervisor or administrator types their own name and password. Wrong passwords count toward the normal sign-in lockout. Locking and unlocking (and who unlocked) are written to the activity log.

### Open the drawer with no sale

**Open drawer** (home tile, or **Open drawer (no sale)** in Cash management) asks why. A supervisor or administrator opens it straight away; a cashier needs a different supervisor or administrator to approve. Each opening is recorded before the printer is asked to open the drawer, so it is logged even if the printer is off. The count shows in the cashier's shift and on the Z report.

### Delivery notes (bon de livraison)

For supervisors and administrators, when goods arrive from the depot or a supplier:

1. Choose the supplier and type the delivery note number.
2. Scan each product (type `24*code` for 24 at once; scanning the same product again adds to its line).
3. Check the quantities and unit costs (the cost starts at the product's current cost), then **Confirm delivery**.

Stock and batches go up as for a purchase, and the note is listed under **Delivery notes received**. The same note number from the same supplier cannot be received twice. Suppliers are added by an administrator in **Suppliers**; supervisors only see their names.

![Delivery note](../docs/screenshots/delivery-note.png)

### Paying

While you scan, the side of the register shows only the amount due, the number of lines and **Pay (F12)**. Pressing Pay opens the payment step: **Cash / Card / Other** buttons, customer and loyalty points, coupon, quick-cash amounts, cash received and change. **F12** or **Enter** in the cash box completes the sale; **Esc** goes back to the ticket, and scanning another item does too. **F4** opens payment with the exact amount. Price overrides are requested from the button above the ticket.

### When a product can't be sold

Instead of a bare "not available", the register says why, in a banner above the ticket:

| Reason | What the banner offers |
|---|---|
| The product is switched off for sale | **Switch on for sale** |
| The system shows no stock, or less than the quantity scanned | **Correct the stock**: enter the quantity counted on the shelf |
| Everything in stock is past its expiry date | Nothing to fix at the till: take it off the shelf and write it off in **Expiry & Batches** |

A supervisor or administrator signed in at the till fixes it straight away. A cashier can press the button too; a different supervisor or administrator then enters their password to approve. Each fix is written to the activity log (`SALE_FIX`) and a stock correction is recorded as a stock adjustment. The item is then added to the ticket.

### Price check, status line and touch mode

- **Price check (F6)** shows a product's price, TVA rate, category, stock (and expired stock) and current offers, and whether it can be sold, without adding it to the ticket. **Add to ticket** adds it.
- The **status line** at the top of the register shows the till's name, the cashier, the open shift, whether the central server is reachable (checked every 30 seconds) and the app version.
- **Touch mode** (Settings → This register → Touch screen) adds a number pad and large buttons under the ticket: scan or type a code, cash received, quantity, price check, hold, resume, receipt lookup, cancel item and cancel ticket. The pad types into the scan box or into cash received.
- The till's name and touch mode are saved on each computer separately (Settings → This register).

### Receipt printer and cash drawer

In **Settings → This register's printer**, choose the receipt printer, paper width (58 mm or 80 mm), whether to print automatically after each sale, and whether to open the cash drawer on cash sales. These choices are saved on each computer separately.

- With a printer chosen and automatic printing on, receipts print straight away with no dialog.
- The cash drawer must be connected to the receipt printer (RJ11 cable). Opening it uses the standard ESC/POS command and needs `pywin32`, which `requirements.txt` installs on Windows. Use **Test cash drawer** to check it.

### Barcode scanner and weighing-scale labels
Most USB POS scanners behave like a keyboard. Focus the Cash Register barcode box, then scan. Configure the scanner to send an Enter suffix after each scan.

For products sold by weight (fruit, vegetables, meat, cheese, etc.), assign a five-digit **Scale PLU** in the product form and set the product selling price as a price per kilogram. The default scale-label format is EAN-13:

- `20` + 5-digit PLU + 5-digit weight in grams + EAN-13 check digit.
- `21` + 5-digit PLU + 5-digit total price in cents + EAN-13 check digit.

Example: prefix `20`, PLU `00123`, payload `00125` produces EAN-13 label `2000123001258`, representing 0.125 kg. Prefix `21`, PLU `00123`, payload `00350` produces `2100123003501`, representing a fixed $3.50 line total. The stock quantity and selling price for a scale product must be maintained in kilograms and dollars per kilogram, respectively. The cashier cart and receipt show the `kg` unit for these scanned scale products; the +/- cart controls adjust weighed lines in 0.05 kg steps. The POS resolves PLU `00123`, adds 0.125 kg to the cart and calculates the line total using the product's per-kg selling price. Price-encoded labels resolve the same PLU and infer quantity from encoded total price divided by the per-kg price. The app validates the EAN-13 check digit before accepting variable-weight labels.

Admins can enable/disable this in Settings and configure the prefix map, for example `20=weight,21=price`. Configure the weighing scale to print a matching EAN-13 layout and to use the same 5-digit product PLUs. Important: the sample `20=weight` / `21=price` field layout is a configurable store-local convention, not a universal GS1 format. GS1 reserves prefixes 02 and 20–29 for restricted-circulation numbering, but the exact allocation and field structure are determined by the relevant GS1 Member Organisation and may vary by country or scale configuration. Confirm your scale manual and the local GS1 rules before enabling it for real transactions. Direct serial/USB scale readings are manufacturer/model-specific and are not included without the scale make/model and protocol manual.

### Stocktaking and package-unit conversions

1. In **Products**, set each product's stock base unit (for example `piece`, `kg`, `litre`, or `bottle`). Stock, purchase cost and selling price are maintained per base unit. For weighed scale products, use `kg`.
2. Open **Stocktaking**, start a draft count, and scan either the normal product barcode or a configured package barcode.
3. Use **Manage package units** to define alternate units. Example: base unit `piece`; package unit `carton`; conversion factor `24`; optional barcode `990000000024`. This means one carton equals 24 pieces.
4. During stocktaking, select the count unit, enter package count and choose **Add count** to accumulate scans. Use **Set exact total** when correcting/recounting a product; this rebases its book quantity to the current stock.
5. Review the variance table and choose **Approve & apply variances**. Only products counted in that session are adjusted. Approval is blocked if stock moved after a product was counted; recount that item before approval. This protects concurrent sales/purchases from being overwritten.
6. During purchase receiving, select a base or package unit, enter quantity and cost per selected unit. Stock, batches and product cost are converted to base units.
7. At checkout, scanning a package barcode adds the converted number of base units. An eligible product promotion applies to those base units.

Package barcodes must be unique. Remove package conversions before changing a product's base unit. Count and approve stocktakes during a quiet period where possible; the application still checks for post-count stock movement before applying adjustments.

### Loyalty points

1. In **Settings**, set **Value of 1 loyalty point** (default 0.01, so 100 points = 1.00 DH or $1). Customers earn 1 point for every whole amount they pay in money.
2. At the register, choose the registered customer, scan the products, then click **Pay with points**. The POS suggests the most points the customer can use for this sale; change the number if they want to keep some.
3. The points pay part of the total, like a payment method. The rest is paid in cash, card or other, and the change is calculated on that rest.
4. The customer earns new points only on the part paid in money. The receipt shows the points used and their value.
5. The cash shift counts only the cash part, and the Z report lists **Loyalty points** as its own line in the payment breakdown, so the drawer still balances.
6. A refund gives back points for the share of the sale that was paid with points, and money for the rest. A partial return is split the same way.

### Promotions and price overrides

1. Sign in as an administrator, open **Products**, select a product, and click **Manage promotions**. Create, edit, or deactivate the product's offers from there.
2. Enter inclusive start and end dates, using the POS host's local calendar in central mode. Choose a percentage discount or a fixed-price bundle. A 3-for-$5 offer prices every complete group of three on the cart line at $5 and charges the regular price for the remaining units.
3. Leave the coupon field empty for an automatic offer. For a coupon offer, enter a reusable code. At checkout, type the code and click **Apply coupon**. Clear the field and click **Apply coupon** again to remove it. If the offer requires a registered customer, select that customer at checkout.
4. Checkout picks the lowest eligible price on each line. Offers do not stack. The receipt records the applied adjustment, and returns prorate the amount actually paid.
5. To override a price, sign in as an administrator or supervisor, select a checkout line, and click **Override selected price**. The override replaces the offer for that line. Enter `-1` to remove it.
6. Cashiers can select a line and click **Request price override**. Enter the proposed unit price and a reason, then have an administrator or supervisor review the line and enter their credentials in the approval dialog. The cashier stays signed in. The approval expires after 10 minutes and applies once, to that cashier and line quantity. Changing the quantity removes the approval. A completed approved override appears in **Activity** and the day's Z report.

For a central installation, update the server and all workstations together. The application adds promotion tables and sale-line fields when it opens the database.

### Product photos
Upload JPG/JPEG/PNG/WEBP/BMP, or use **Take photo** with a connected webcam. Webcam capture requires OpenCV and camera access permission. Uploaded images are normalized and resized before storage.

### End-of-day close (Z report)

1. Have each cashier close their shift in **Cash Management** and enter the counted cash.
2. Sign in as an administrator or supervisor and go to **Sales Reports → End-of-day Z report**. Review gross sales, refunds, net sales, payments by tender, cash movements, and expected versus counted cash for each closed shift.
3. Choose **Close business day** to save a numbered snapshot. Closing today locks sales, refunds, and register activity until the next local calendar day. A repeated close returns the original report.
4. To reprint, select the business date and choose **Print saved report**.

The local calendar comes from the central host in multi-computer mode and from the POS computer in single-computer mode. Sales, refunds, and cash movements are grouped by their transaction date. Full shift reconciliation appears on the date the shift closed, including shifts that span midnight. For central installations, update the host and workstations together.

### Receipt lookup and duplicate printing

Open **Receipt lookup** from **Cash Register** or the **Sales Reports** page. Search by receipt number, date, payment method, or cashier username. Date filters use the POS host's local calendar. Cashiers can search their own sales; supervisors and administrators can search all sales.

Select a receipt to see the original line totals, applied adjustments, and quantities already returned. **Print duplicate** opens a receipt marked **DUPLICATE** with the original charged amounts. Supervisors and administrators can also choose **Process return** to open the existing refund workflow for that sale.

Cashiers can choose **Request refund** on a receipt they issued. Select the item, quantity, restock choice, reason, and refund method. An administrator or supervisor reviews the exact refund amount and approves it with their credentials while the cashier stays signed in. Cash refunds require an open shift for the cashier. The POS records the refund and stock adjustment and includes the approval in **Activity** and the **Z report**. Card refunds are recorded in the POS and must also be issued on the payment terminal.

Older sales still use their stored prices, discounts, and amounts. Sales made after this update also retain the store name and item units on the receipt. Update the central host and workstations together to use receipt lookup in central mode.

### Hold and resume sales

From **Cash Register**, click **Hold sale** and optionally enter a customer name or reference. The cart is saved and checkout clears for the next customer. Click **Resume sale** and choose one of your saved carts to continue.

Held carts do not reserve stock. On resume, the POS reloads current prices and available quantities and rechecks the customer, coupon, and promotions. Price overrides and their approvals are cleared. Review the totals and request any required approval again before taking payment. Hold your current cart before resuming another.

Held carts stay available until paid. If two registers resume the same held cart, only one can complete it. Reholding edits saves a new revision, and checkout rejects a stale revision loaded on another register. Update the central host and workstations together for central use.

### Receipt and barcode label printing
The receipt and Code 128 label workflows open the Windows print dialog. Select the installed printer there. The label output is a basic two-column sheet layout; use the printer's scaling and media settings to match the label stock. This is not a model-specific thermal-printer or cash-drawer kick driver.

---

## Multi-computer setup

The central server runs on one PC that remains powered on and connected to the store's private LAN.

### 1. Host PC

1. Install the project and dependencies on the host PC.
2. Leave **Central server URL** blank in Settings on the host PC so its desktop app uses its local database.
3. Double-click `run_server.bat`. The API listens on port `8000` on the host's network interfaces.
4. Allow Python/port `8000` through Windows Defender Firewall on **Private networks only**.
5. Find the host PC's LAN IPv4 address with `ipconfig` (for example `192.168.1.10`).
6. Keep the server window running while cashier computers are in use.

The first launch creates the default `admin / admin123` account in the host database if no users exist. Change the password and create supervisor and cashier accounts from the host database.

### 2. Each cashier/admin workstation

1. Install and open Retail POS locally on that workstation.
2. Sign in to its initial local app using the default local admin account (`admin / admin123`).
3. Open **Settings** and enter the host URL, for example:

```text
http://192.168.1.10:8000
```

4. Save and restart Retail POS.
5. Sign in using the accounts created on the host PC. After connecting, product and transaction data come from the central host database.

You can also set the URL directly in `%LOCALAPPDATA%\RetailPOS\connection.json`:

```json
{
  "server_url": "http://192.168.1.10:8000"
}
```

Leave the URL blank on the host PC. Do not configure the host to connect back to itself as a client.

### Network/security warning
The included API uses HTTP by default and is intended for a trusted private LAN test/deployment only. Do not expose port 8000 to the internet, do not configure router port forwarding, and do not use public Wi-Fi. For production deployment, put the API behind HTTPS/TLS, restrict firewall access to store workstations, maintain strong user passwords, and arrange off-device backups. API sessions are in-memory and users must sign in again if the server restarts.

### Restoring a central database
For a central installation, stop the server first, preserve a copy of the current database, restore the `.db` backup on the host PC, then start the server again. The in-app Restore button is for local single-PC mode; it deliberately does not replace a live central database from a client workstation.

---

## Backups

- Admins can create a manual backup from **Settings**.
- Automatic database backups are enabled by default. Each new Z report triggers a verified backup after the day close is committed. Administrator startup also creates a backup when needed.
- Every new backup is restored into a temporary database and checked for SQLite integrity, database references, schema, and table counts before the backup file is published.
- **Settings** shows the last verified backup, its location, and the latest failure. Choose **Back up and verify now** to retry or create a verified backup immediately.
- In central mode, these backups and their verification run on the host computer. Update the host and workstations together.
- If a backup fails, the saved Z report stays closed and the previous successful backup is retained.
- Backup files contain the SQLite database. Product image files are stored separately under the application data folder.
- The app retains the latest 30 automatic backup files in the local `backups` folder.
- Local single-PC databases can be restored from Settings. The restore action makes an emergency backup first and asks for confirmation.
- In central mode, admin backup requests download a consistent database snapshot from the host; central restore is performed on the host with the server stopped.
- **Upgrading from 3.2 or earlier:** the first start converts stored amounts to whole centimes, once, in a single step. A copy of the database from before the change is kept in `backups` as `before-centimes-<date>.db`. Restoring an older backup converts it the same way. In central mode, update the server and every register together.

---

## Run the central server manually

The batch file installs server-only dependencies and starts Uvicorn. Or run:

```bat
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-server.txt
python -m uvicorn server.api:app --host 0.0.0.0 --port 8000
```

Health check: `http://127.0.0.1:8000/health` from the host PC.

## Test on a Windows PC

- `run_tests.bat` installs everything into `.venv`, runs the automated tests and a Qt screen check, and writes the results to `test_results.txt`. It uses temporary data, never the store database.
- `run_qt_check.bat` reruns only the Qt screen check (results in `qt_results.txt`).
- `run_pos_test.bat` opens the POS with a separate database in `test_data\`, so you can try things without touching real store data.
- `RetailPOS.exe --self-test report.txt` checks that an installed copy works: it opens the program invisibly on a throwaway database, makes a sale, renders a receipt and a barcode label, checks the camera and printer libraries, and writes the results to `report.txt`. Store data is never touched. Every Windows release runs this check before the download is published.

## Build a Windows executable

```bat
pip install -r requirements.txt
pip install pyinstaller
pyinstaller --noconfirm --windowed --name RetailPOS --icon installer\retailpos.ico --collect-all cv2 --collect-all barcode main.py
```

The build is created under `dist\RetailPOS\`. `build_exe.bat` does the same and, when [Inno Setup 6](https://jrsoftware.org/isdl.php) is installed, also builds the setup wizard from `installer\RetailPOS.iss` into `dist-installer\`. Every GitHub release builds both, installs the setup on a clean Windows machine, runs the self-test on the installed program, updates it and uninstalls it before attaching the files. Test on the target Windows devices before store use and keep the separate `%LOCALAPPDATA%\RetailPOS` data folder backed up.

---

## Validation and remaining deployment checks

The project includes automated database tests for authentication, product/photo storage, sales, stock deduction, purchase receiving, supplier balances/payments, customer loyalty, returns, cash shift reconciliation, expense/profit reporting, backup/restore, EAN-13 variable-weight barcode decoding/check-digit validation, package barcode sales, carton-based purchases, stocktake conversion/approval, stale-count protection, and stocktake cancellation. The central API was exercised with an integration check covering photo upload/download, product and supplier workflows, sales, returns, reports, backup snapshots and admin/cashier access restrictions.

The graphical Windows interface and printer/webcam behavior still need to be run on the target Windows PCs with the actual scanner, camera, label stock and receipt printer. The build has not been packaged into a signed Windows installer in this development environment.

Before live commercial use, confirm applicable tax/invoice/accounting rules, test refund procedures, enable HTTPS for central mode, verify firewall restrictions, test restore procedures, and consider a server database such as PostgreSQL/MySQL if many terminals will be writing concurrently.


## Supermarket development roadmap

### Delivered in this update
1. Administrator dashboard: management KPIs, low-stock alerts, expiry alerts, recent sales, top products and seven-day sales trend.
2. Expiry and batch tracking: purchase lot numbers and expiry dates, FEFO allocation at sale, expired-stock sale blocking, batch write-offs, and a dedicated expiry page.

### Already included from the earlier retail-management edition
- Supplier management and purchase receiving.
- Cashier opening/closing shifts and cash reconciliation.
- Customer records and basic loyalty-point accrual.
- Returns/refunds, expense entry, financial reports, barcode labels, backup/restore and central-server connectivity.

### Delivered in this update
3. Stocktaking and packaging conversions: admin-created count sessions, product/package barcode scanning, package-to-base-unit conversion, exact recounts, variance review, admin approval, movement audit and stale-count protection. Purchases can be received by carton/pack quantity and costs normalize to base units; package barcodes are also accepted at checkout.

4. Promotions: date-bounded offers, multi-buy pricing, coupon codes, registered-customer eligibility and administrator price overrides.

### Next recommended development priorities
5. Multi-branch operation: branch/warehouse records, branch-level inventory and reporting, transfers, and branch-aware cash shifts. The existing central server is multi-terminal for one store, not yet true multi-branch.
6. Offline operation and sync: local transaction queue, idempotent upload, conflict handling and recovery after network outages.
7. Scale hardware drivers: direct serial/USB scale readings require a specific manufacturer, model and protocol; variable-weight label scanning is already present.

The items in the final section are roadmap work, not features currently included in this package.

## Latest supermarket update
See `../CHANGELOG_SUPERMARKET.md` for the administrator dashboard additions, batch/expiry management, validation performed, and next planned supermarket modules.
