# Till home screen, lock, no-sale drawer and delivery notes (3.6)

## Intent
Ilias works at a BIM store and wants Retail POS to follow the practical workflow of a supermarket till, without copying BIM's look. Step 1 adds the parts of that workflow the app lacks. Multi-store and cloud are step 2, designed separately.

## Goals
1. **Home screen** after login: large tiles for Sell, Price check, Refund, Receipt lookup, Delivery notes, Cash management, Open drawer, Lock, Log out. A role sees only the tiles it may use. The status line (till, cashier, shift, server, version) sits on top. Works by touch and keyboard (tiles numbered 1–9; F-keys keep working everywhere).
2. **Lock**: covers the window with the cashier's name and a password box. The same user unlocks with their password; a different supervisor or administrator can unlock (logged `TILL_UNLOCK` with who). The ticket in progress is untouched. Ctrl+L locks from any screen.
3. **Open drawer (no sale)**: asks for a reason. Managers open it directly; a cashier needs a different supervisor's approval. Logged `DRAWER_OPEN`, counted per shift and shown on the Z report.
4. **Delivery notes (bon de livraison)**: receiving goods from the depot or a supplier. Enter the note number and supplier, scan products (or type `12*code`), see the lines and totals, confirm. Stock and batches go up through the existing purchase code, with the note number kept. Unit cost defaults to the product's current cost. Managers (supervisor, administrator) only. A list shows past notes.

## Non-goals
- Multi-store, cloud sync, offline sales (step 2).
- Customer delivery notes (goods sent to a customer).
- Checking a delivery against a depot's expected list (no data source for it yet).

## Anti-goals
- Copying BIM's layout, colours, names or logo.
- Losing any existing page. (Update 11:36: Ilias asked for one menu, so the sidebar was removed; every page stays reachable from the home screen, and a top bar with Home (F10) is on every page.)
- Slowing a cashier down: after login a cashier with an open shift can go straight to Sell with Enter.

## Approaches considered
- **Home page inside the existing window (chosen).** A new "home" page in the page stack, shown first after login. Reuses navigation, roles and translations.
- Separate launcher window before the main window: duplicate role logic, two windows to manage. Rejected.
- Replace the sidebar with tiles: loses fast access for admins. Rejected.

## Decisions (Claude's calls, stated to Ilias)
- "Bon de livraison" means goods arriving at the store (Ilias did not correct this guess).
- Delivery notes reuse `receive_purchase`, adding a `delivery_note` column on purchases (migration).
- Drawer-open count per shift goes into the shift summary and Z report.
- Server endpoints for every new action so multi-till setups keep working.
- EN/FR/AR translations for every string; tests and Qt screen checks for each feature.
