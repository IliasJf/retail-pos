# Retail POS

[![Tests](https://github.com/IliasJf/retail-pos/actions/workflows/tests.yml/badge.svg)](https://github.com/IliasJf/retail-pos/actions/workflows/tests.yml)
[![Latest release](https://img.shields.io/github/v/release/IliasJf/retail-pos)](https://github.com/IliasJf/retail-pos/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

Point-of-sale and store management for small shops and supermarkets, built with Python, PySide6 (Qt) and SQLite. Runs on one Windows PC, or on several registers sharing a central server on the shop's network.

- Barcode and weighing-scale checkout with keyboard shortcuts, product search and quick cash buttons
- A customer display on a second monitor: items, amount due, change and thanks
- A home screen with numbered tiles for the till's jobs; lock the till (Ctrl+L); open the drawer with no sale (logged, approved); delivery notes for receiving goods
- When a product can't be sold, the register says why (switched off, no stock, expired) and a supervisor can fix it at the till; price check (F6), a till status line and a touch-screen mode with a number pad
- TVA per product (prices include tax), receipts with ICE and tax breakdown, configurable currency (MAD/DH, USD, EUR…)
- Stock, batches and expiry (FEFO), stocktaking, purchases, suppliers, promotions and coupons
- Customer loyalty points that customers earn and spend at the register
- Three roles: cashier, supervisor and administrator, with approvals for price changes and refunds ([who can do what](Retail_POS/README.md#user-roles))
- Cash shifts, returns, Z report, backups
- English, French and Arabic (right-to-left)

[![Watch the 51-second demo: the home screen, a sale from scan to payment and receipt, lock, delivery notes, the dashboard and the Z report](docs/demo/poster.jpg)](https://iliasjf.github.io/retail-pos-demo.mp4)

*51-second demo, recorded from the real app (3.6): [watch it](https://iliasjf.github.io/retail-pos-demo.mp4) or [download it](docs/demo/retail-pos-demo.mp4).*

![Cash register with TVA and DH currency](docs/screenshots/checkout.png)

| Dashboard | Receipt with ICE and TVA |
|---|---|
| ![Dashboard](docs/screenshots/dashboard.png) | ![Receipt](docs/screenshots/receipt.png) |
| **Products** | **Arabic, right-to-left** |
| ![Products](docs/screenshots/products.png) | ![Arabic checkout](docs/screenshots/checkout-arabic.png) |
| **Home screen** | **Touch mode, with a product that can't be sold** |
| ![Home screen](docs/screenshots/home.png) | ![Touch mode](docs/screenshots/touch-mode.png) |

### What a cashier and a supervisor see

A cashier gets only the register, their own cash shift and their own sales. A supervisor also gets returns and sales reports. The screenshots above are the administrator's view. See [User roles](Retail_POS/README.md#user-roles) for every permission.

| Cashier: register, customer paying with loyalty points | Cashier: dashboard with only their own sales |
|---|---|
| ![Cashier register](docs/screenshots/cashier-checkout.png) | ![Cashier dashboard](docs/screenshots/cashier-dashboard.png) |
| **Cashier: their own cash shift** | **Supervisor: every cashier's sales, Z report** |
| ![Cashier cash shift](docs/screenshots/cashier-cash.png) | ![Supervisor reports](docs/screenshots/supervisor-reports.png) |

The application is in [`Retail_POS/`](Retail_POS). See [`Retail_POS/README.md`](Retail_POS/README.md) for installation and use, and [`CHANGELOG_SUPERMARKET.md`](CHANGELOG_SUPERMARKET.md) for what changed.

## Download

From the [latest release](https://github.com/IliasJf/retail-pos/releases/latest):

- **`RetailPOS-setup-<version>.exe`** (recommended): a setup wizard in English or French. It installs for the current Windows user (no administrator password), adds Start menu and desktop shortcuts and an uninstaller. Run a newer one to update.
- **`RetailPOS-windows-<version>.zip`**: the portable version; unzip it and run `RetailPOS.exe`.

No Python needed. First sign-in: `admin` / `admin123`; you will be asked to choose a new password. Because the program is not code-signed, Windows may show "Windows protected your PC": choose **More info**, then **Run anyway**.

## Roadmap

Planned work is tracked in [issues](https://github.com/IliasJf/retail-pos/issues): multi-branch stores, offline sales, live scale readings, loyalty redemption and a signed installer.

## Run from source

Install Python 3.10+, then double-click `Retail_POS/run_pos.bat`. Run `Retail_POS/run_tests.bat` to run the test suite.

## License

[MIT](LICENSE)
