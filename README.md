# Retail POS

[![Tests](https://github.com/IliasJf/retail-pos/actions/workflows/tests.yml/badge.svg)](https://github.com/IliasJf/retail-pos/actions/workflows/tests.yml)
[![Latest release](https://img.shields.io/github/v/release/IliasJf/retail-pos)](https://github.com/IliasJf/retail-pos/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

Point-of-sale and store management for small shops and supermarkets, built with Python, PySide6 (Qt) and SQLite. Runs on one Windows PC, or on several registers sharing a central server on the shop's network.

- Barcode and weighing-scale checkout with keyboard shortcuts, product search and quick cash buttons
- TVA per product (prices include tax), receipts with ICE and tax breakdown, configurable currency (MAD/DH, USD, EUR…)
- Stock, batches and expiry (FEFO), stocktaking, purchases, suppliers, promotions and coupons
- Cash shifts, returns with supervisor approval, Z report, backups
- English, French and Arabic (right-to-left)

The application is in [`Retail_POS/`](Retail_POS). See [`Retail_POS/README.md`](Retail_POS/README.md) for installation and use, and [`CHANGELOG_SUPERMARKET.md`](CHANGELOG_SUPERMARKET.md) for what changed.

## Download

Get `RetailPOS-windows-<version>.zip` from the [latest release](https://github.com/IliasJf/retail-pos/releases/latest), unzip it and run `RetailPOS.exe`. No Python needed. First sign-in: `admin` / `admin123`; you will be asked to choose a new password.

## Run from source

Install Python 3.10+, then double-click `Retail_POS/run_pos.bat`. Run `Retail_POS/run_tests.bat` to run the test suite.

## License

[MIT](LICENSE)
