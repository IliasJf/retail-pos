# Retail POS — Supermarket Edition changelog

## Delivered modules

### Customer display (3.7.0, December 2026)
- A second monitor facing the customer (Settings → This register → Customer display: off, in a window to try it, or full screen on a chosen monitor). Shows Welcome when idle, the last item and the amount due while scanning, cash and change while paying, then Thank you; "This till is paused" while locked. Customer's first name and points only, never the phone. Follows the till's language and direction. If the monitor is missing the till works without it.
- 135 automated tests and 134 Qt screen checks pass.

### 3.6.1 (December 2026)
- Delivery notes show the time they were received in the store's local time (they were one hour behind in Morocco).
- With a central server, if the server cannot be reached while a till is locked, the lock screen says so and offers Log out, so the till is never stuck. A server that refuses the password still keeps the till locked.
- Home tiles grow to fill large screens.
- Delivery notes show whole pieces as whole numbers (48, not 48.000) and costs with two decimals.
- New 51-second demo video of the 3.6 screens.

### Till workflow: home screen, lock, drawer, delivery notes (3.6.0, December 2026)
- One menu: the till opens on a home screen with ten numbered tiles (Sell, Price check, Refund, Receipt lookup, Delivery notes, Cash management, Open drawer, Lock, More, Log out), filtered by role. Keys 1–9, 0 and Enter. The left-hand menu is gone; More opens the other pages as tiles, and every page has a top bar with Home (F10).
- Lock the till (Ctrl+L): the same cashier or a supervisor unlocks; the ticket is kept; attempts count toward the sign-in lockout; logged. In central-server mode unlocking checks the password without signing anyone in (`POST /auth/check`, `/till/lock`, `/till/unlock`).
- Open the drawer with no sale: reason required, supervisor approval for cashiers, recorded before the printer is asked, counted per shift and on the Z report (`POST /drawer/open`).
- Two-step payment: while scanning, the side shows only the amount due and Pay (F12); the payment step has big Cash / Card / Other buttons, customer, points, coupon, quick cash, cash received and change. F12 or Enter completes, Esc goes back. Price override moved above the ticket.
- Delivery notes for supervisors and administrators: supplier, note number, scan with `24*code`, adjust quantity and cost, confirm. Duplicate notes from the same supplier are refused (`GET/POST /delivery-notes`, `GET /delivery-notes/suppliers`).
- 123 automated tests, 115 Qt screen checks and the 10-step self-test pass.

### Clearer register for cashiers (3.5.0, December 2026)
- When a scanned product can't be sold, the register now says why: switched off for sale, no stock (or not enough), or everything in stock past its expiry date. A supervisor or administrator can switch it on or correct the stock from the banner at the till; a cashier gets a different supervisor's approval. Fixes are logged and stock corrections recorded as adjustments. Works on a single computer and through the central server (`GET /products/sale-status`, `POST /products/{id}/sale-fix`).
- Price check (F6): price, TVA, stock, expired stock, offers and whether the product can be sold, without touching the ticket.
- Status line on the register: till name, cashier, open shift, central server reachable or not, app version.
- Touch mode for touch-screen tills: number pad and large buttons for scan, cash, quantity, price check, hold, resume, receipt lookup, cancel item and cancel ticket.
- The release build now stops if the release tag and the version in the code differ.
- Also in this release: the small-screen fix for cash received and change (below).
- 100 automated tests, 64 Qt screen checks and the 10-step self-test pass.

### Demo video and small-screen register (December 2026)
- A 43-second demo video of the real app (`docs/demo/`), made by `tests/make_demo_frames.py` and `tests/make_demo_video.py`.
- Fixed: on 1366x768 screens, after a loyalty payment, the cash received box and the change were pushed out of view in the payment panel. They are now pinned above Complete sale and always visible. A screen check covers it.
- 89 automated tests and 42 Qt screen checks pass.

### Amounts stored as whole centimes (December 2026)
- Sale totals, line totals, TVA, cash given and change, loyalty-point payments, refunds, cash shifts, purchases, supplier payments and expenses are stored as whole centimes, so reports add up exactly. Unit prices and unit costs keep full precision.
- Existing databases are converted once at startup, in one transaction, after a safety copy (`backups/before-centimes-<date>.db`). Receipt numbers carry on where they were.
- Checked by running a full trading day (sales, bundles, coupons, weighed items, loyalty points, approved price changes, returns, shifts, purchases, expenses, stocktake, Z report) on the old and new code: every report is identical, and an old database opened by the new code gives the same figures.
- 89 automated tests, 37 Qt screen checks and the 10-step self-test pass.

### Cashier and supervisor screens (December 2026)
- README screenshots now show what a cashier and a supervisor see, not only the administrator.
- Fixed: in single-computer mode a cashier's dashboard showed the whole store's takings and other people's sales. It now shows only their own sales, as documented and as the central server already did.
- Fixed: after paying part of a sale with loyalty points, the big amount on the register now shows what is left to pay.
- 86 automated tests and 37 Qt screen checks pass.

### Sign-in lock survives a restart (December 2026)
- Failed sign-ins are saved in the database, so restarting the app or the central server no longer clears a lock.
- Resetting a user's password (Users page) lifts their lock right away.
- 85 automated tests and 35 Qt screen checks pass.

### Self-test for the Windows download (December 2026)
- `RetailPOS.exe --self-test report.txt` opens the program invisibly on a throwaway database, makes a sale, renders a receipt and a barcode label, and checks the camera, image and printer libraries.
- The Windows release build runs it on the finished `.exe`, so a download that cannot start is never published.
- 83 automated tests and 35 Qt screen checks pass.

### Spend loyalty points (December 2026)
- Customers can pay part of a sale with their points; the value of one point is a setting.
- Points work like a payment: tax and sales totals are unchanged, the cash shift counts only the cash part, and the Z report shows a "Loyalty points" line.
- Points are earned only on the part paid in money; refunds give points back for the share paid with points.
- 82 automated tests and 35 Qt screen checks pass.

### Supervisor role (December 2026)
- New **Supervisor** role between cashier and administrator: sells, approves cashier price changes and refunds, changes prices and processes returns directly, sees all receipts and sales reports, and runs the Z report and day close.
- Products, prices, stock, users, settings and backups stay administrator-only; a supervisor can open shifts and move cash only on their own drawer.
- Existing databases are upgraded automatically to accept the new role.
- The README has a full "who can do what" table.
- 76 automated tests and 31 Qt screen checks pass.

### Tax, faster checkout, printing and translations (December 2026)
- TVA: per-product tax rate (prices include tax), tax stored on every sale line, receipt breakdown by rate with store address and ICE, Z report tax by rate net of refunds, default rate for new products.
- Currency code, symbol and symbol position are settings (e.g. MAD / DH after the amount).
- Keyboard checkout: F1–F12 shortcuts, `qty*barcode`, product search by name, inline scan errors with a beep, quick cash buttons.
- Direct printing to a chosen receipt printer (58/80 mm), automatic printing, ESC/POS cash drawer opening on cash sales; saved per computer.
- Remaining English screen texts translated into French and Arabic; switching language now updates every page without a restart.
- `main_window.py` split into one module per screen area under `pos/screens/`.
- 70 automated tests pass.

### Security and money fixes (December 2026)
- Central API sessions expire after 8 idle hours or 24 hours, and are revoked when a user is disabled or has their password reset. Every request re-checks that the account is still active.
- Sign-in and supervisor approvals lock an account for 5 minutes after 5 wrong passwords.
- The default `admin / admin123` account must choose a new password on first sign-in (also applied to existing databases still using it). Users can change their own password in Settings; an admin reset forces a change at next sign-in.
- Line totals, discounts, change and refunds are calculated in Decimal and rounded half-up to the cent. Example: 0.5 kg at $1.19 is now $0.60 (was $0.59).
- Dashboards and the financial report now use the same local calendar day as the Z report.
- Sales only accept Cash, Card or Other as the payment method.
- 54 automated tests pass (17 new).

### Modern desktop interface
- Shared light theme with emerald actions, consistent forms and dialogs, and clearer focus and selection states.
- Checkout separates the cart from the payment panel, with a prominent amount due and payment action.
- Product names receive more table space. Narrow checkout layouts hide the barcode column while retaining the scan input.
- Dashboard reports scroll with readable row heights. Settings and the sign-in and product dialogs follow the shared visual system.
- Qt workflow checks passed for checkout controls, held carts, backups, navigation and language changes.

### Verified backups after day close
- Each new Z report triggers a host database backup after the day-close transaction commits.
- Backups are restored into a separate database, then checked for integrity, references, schema and record counts before publication.
- Settings shows the last verified backup, file location and latest error, with a Back up and verify now action.
- Failed backup attempts preserve the closed day and the last good backup. Startup retries interrupted or failed attempts.
- 37 automated database tests passed, plus Qt Settings and live central-server backup checks.

### Hold and resume sales and modern navigation
- Cashiers can hold carts with a reference and resume their own saved carts after restarting.
- Current prices, stock and promotion eligibility are checked on resume. Price approvals must be requested again.
- Held carts are consumed in the sale transaction, with revision checks to protect against another register completing or changing the same cart.
- Light sidebar with collapsible Store, Stock, Business and System groups, highlighted current page, keyboard focus states, and readable scrolling.
- 33 automated database tests passed, along with Qt checkout and local HTTP integration checks.

### Language in Settings
- Moved the English, French and Arabic selector from the sidebar into Settings.
- Cashiers have a Settings page for language selection. Administrator Settings includes store management controls.
- Verified language switching and persistence through the Qt controls.

### Sidebar readability
- Scrollable navigation with readable row heights and a width based on the translated menu labels.
- Transparent sidebar label backgrounds and a corrected Cash payment label.
- Qt window and dialog checks passed, including menu text dimensions in English, French and Arabic at 1270 × 690.

### Supervisor-approved refunds
- Cashiers can request full or partial line returns from their own receipts. An administrator approves the quoted amount, reason, refund method, and restock choice.
- Refunds use the original amount paid. Checkout rechecks the quote and remaining quantity in the transaction that records the return.
- The return, Activity, and Z report retain the approver.

### Supervisor-approved price overrides
- Cashiers can request a line price override without changing accounts. An administrator reviews the requested price and reason and approves using their credentials.
- Approvals expire after 10 minutes, cover one cashier and cart line, and are consumed only when the sale commits.
- Used approvals record the receipt number, cashier, approver, reason, and price change in Activity and the Z report.

### Receipt lookup and duplicate printing
- Search by receipt number, business date, cashier and payment method.
- Cashier history is scoped to the signed-in cashier. Administrators can view all receipts and start returns from a selected sale.
- Duplicate printing uses stored sale values, and the lookup shows returned quantities separately.

### Store-wide Z report
- Administrator preview and numbered, saved daily close with reprinting.
- Gross sales, refunds, net sales, payments by tender, cash movements and cashier shift reconciliation.
- Open shifts block closing, and finalization locks the closed date against further sales, refunds and register activity.

### Promotions
- Product-specific percentage discounts and fixed-price bundles with inclusive start and end dates.
- Reusable coupon codes and optional registered-customer eligibility.
- Checkout quotes revalidated when saving the sale, administrator-only price overrides, receipt adjustments, and prorated refunds.
- 27 database tests passed. Windows UI, central HTTP runtime, and peripherals remain to be tested.

### Administrator dashboard
- Today's sales and transaction count.
- Active products and low-stock SKU count.
- Today's gross profit estimate and inventory valuation at cost.
- Expired / upcoming batch alerts and supplier payables.
- Recent sales, top-selling products and seven-day sales trend.

### Product photos, roles and cashier checkout
- Product photo upload and optional webcam capture.
- Barcode, Scale PLU, product name, category, purchase cost, selling price and stock.
- Admin and cashier roles, with management pages restricted to admins.
- Cashier barcode checkout, tender selection, receipt preview/printing and stock deduction.

### Purchasing, batches, expiry and FEFO
- Supplier records, purchases, purchase receipts and supplier payments.
- Batch/lot number and expiry-date capture on purchase receiving.
- FEFO sales allocation: earliest-expiring eligible stock is consumed first.
- Expired stock cannot be sold; admins can write off expired/damaged batch quantities with a reason.

### Variable-weight / price barcode labels
- EAN-13 validation and configurable local prefix rules for weight- or price-encoded labels.
- Five-digit Scale PLU lookup and fractional kg stock deduction.
- Important: field layouts vary by scale and local GS1 rules. The included prefix/field format is an example configuration, not a universal standard. Direct USB/serial scale protocols are hardware-specific and are not included without a model/protocol specification.

### Stocktaking and package-unit conversions
- Per-product base units, for example piece, bottle, kg or litre.
- Alternative units such as pack/carton/case with conversion factors and optional unique package barcodes.
- Package barcodes work at checkout; purchase receiving can enter package quantities and package-level costs while normalizing stock/cost to base units.
- Draft stocktake sessions, barcode/package scanning, additive counts, exact recounts, variance review, cancellation and admin approval.
- Approval applies only counted items and is blocked if stock changed after counting. Recount the affected item before applying the variance.

### Other retail-management features
- Customer profiles and basic loyalty accrual.
- Sales returns/refunds, cash shifts and cash reconciliation.
- Expense entry and financial summary (gross sales, refunds, COGS, gross profit and net profit).
- Barcode label printing, activity log, backup/restore and central API support for multiple workstations.
- English default, French and Arabic, USD currency.

## Validation performed
- 24 automated database tests passed, including package-unit and stocktake tests.
- Python syntax compilation passed for the desktop app, API and tests.
- Manual central API integration exercise passed for product/package lookup, stocktake creation/count/approval and admin-only permissions.
- Database migration check passed for upgrading earlier products tables with default base units.
- PySide6 was not installed in the build environment, so the graphical UI, scanner, webcam, label printer and receipt printer still require testing on the target Windows PCs.

## Deployment cautions
- The application source package is not a signed Windows installer.
- The current central API uses HTTP and host-local SQLite for small trusted private-LAN testing. Do not expose it to the internet. Production deployment should use HTTPS/TLS, restrictive firewall rules, strong passwords, off-device backups and a server-grade database where write concurrency requires it.
- Confirm local tax, invoicing and accounting requirements before commercial use.
