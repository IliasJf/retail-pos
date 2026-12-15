"""Central Retail POS API for trusted private LAN deployments.
Run with: uvicorn server.api:app --host 0.0.0.0 --port 8000
Use HTTPS/reverse proxy and a firewall before any production deployment.
"""
from __future__ import annotations
import base64
import secrets
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Depends, HTTPException, Header
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel, Field

from pos import database as db
from pos.paths import DB_PATH, IMAGE_DIR, BACKUP_DIR
from pos.images import save_product_image
from server.sessions import SessionStore

app = FastAPI(title="Retail POS Central Server", version="1.0.0")
SESSIONS = SessionStore()

db.initialize()

class LoginBody(BaseModel):
    username: str
    password: str

class UserBody(BaseModel):
    username: str
    password: str
    role: str = "cashier"

class PasswordBody(BaseModel):
    password: str

class PasswordChangeBody(BaseModel):
    old_password: str
    new_password: str

class ActiveBody(BaseModel):
    active: bool

class SettingBody(BaseModel):
    value: str

class ProductBody(BaseModel):
    barcode: Optional[str] = None
    scale_code: Optional[str] = None
    base_unit: str = "piece"
    name: str
    category: str = ""
    cost_price: float = Field(ge=0)
    price: float = Field(ge=0)
    stock: float = Field(ge=0)
    tax_rate: Optional[float] = None
    image: Optional[dict] = None
    username: str = ""

class CheckoutBody(BaseModel):
    cart: list[dict]
    cashier: str
    customer_id: Optional[int] = None
    coupon: str = ""

class SaleBody(CheckoutBody):
    payment_method: str = "Cash"
    amount_tendered: float = 0
    expected_lines: Optional[list[float]] = None
    held_sale_id: Optional[str] = None
    held_revision: Optional[int] = None
    points_redeemed: int = Field(default=0, ge=0)

class HeldSaleBody(BaseModel):
    cart: list[dict]
    customer_id: Optional[int] = None
    coupon: str = ""
    note: str = ""
    revision: int = Field(default=0, ge=0)

class PriceApprovalBody(BaseModel):
    product_id: int
    quantity: float = Field(gt=0)
    regular_price: float = Field(ge=0)
    unit_price: float = Field(ge=0)
    reason: str
    approver: str
    password: str

class SaleFixBody(BaseModel):
    action: str
    quantity: float | None = None
    approver: str = ""
    password: str = ""

class PromotionBody(BaseModel):
    product_id: int
    name: str
    starts_on: str
    ends_on: str
    kind: str
    value: float
    bundle_qty: int = 1
    coupon: str = ""
    members_only: bool = False

class StockBody(BaseModel):
    quantity: float
    note: str = ""
    username: str

class ProductUnitBody(BaseModel):
    unit_name: str
    conversion_factor: float = Field(gt=0)
    barcode: str = ""
    username: str = ""

class StocktakeCreateBody(BaseModel):
    username: str
    notes: str = ""

class StocktakeCountBody(BaseModel):
    product_id: int
    unit_id: Optional[int] = None
    quantity: float = Field(ge=0)
    username: str
    replace: bool = False

class StocktakeActionBody(BaseModel):
    username: str = ""

class BatchWriteoffBody(BaseModel):
    quantity: float = Field(gt=0)
    reason: str
    username: str

class CustomerBody(BaseModel):
    name: str
    phone: str = ""
    email: str = ""

class SupplierBody(BaseModel):
    name: str
    contact_name: str = ""
    phone: str = ""
    email: str = ""
    address: str = ""

class PurchaseBody(BaseModel):
    supplier_id: int
    lines: list[dict]
    username: str
    paid_amount: float = Field(default=0, ge=0)

class DeliveryNoteBody(BaseModel):
    supplier_id: int
    lines: list[dict]
    delivery_note: str

class DrawerOpenBody(BaseModel):
    reason: str
    approver: str = ""
    password: str = ""

class SupplierPaymentBody(BaseModel):
    amount: float = Field(gt=0)
    note: str = ""
    username: str = ""

class ShiftOpenBody(BaseModel):
    cashier: str
    opening_cash: float = Field(ge=0)

class ShiftMovementBody(BaseModel):
    cashier: str
    movement_type: str
    amount: float = Field(gt=0)
    note: str = ""

class ShiftCloseBody(BaseModel):
    cashier: str
    counted_cash: float = Field(ge=0)

class ZReportCloseBody(BaseModel):
    business_date: str

class ReturnBody(BaseModel):
    sale_item_id: int
    quantity: float = Field(gt=0)
    restock: bool = True
    cashier: str
    reason: str = ""
    refund_method: str = "Cash"

class ApprovedReturnBody(BaseModel):
    sale_item_id: int
    quantity: float = Field(gt=0)
    restock: bool
    reason: str
    refund_method: str
    approver: str
    password: str
    expected_refund: float = Field(ge=0)
    expected_returned_quantity: float = Field(ge=0)

class ExpenseBody(BaseModel):
    category: str
    description: str = ""
    amount: float = Field(gt=0)
    username: str


def _bearer_token(authorization):
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Sign-in required")
    return authorization.split(" ", 1)[1].strip()


def signed_in_user(authorization: str | None = Header(default=None)):
    """Valid session for an account that is still active (password change may still be pending)."""
    token = _bearer_token(authorization)
    session = SESSIONS.get(token)
    if not session:
        raise HTTPException(401, "Session expired; sign in again")
    # Re-read the account on every request so disabling a user or changing a role applies immediately.
    user = db.session_user(session["id"])
    if not user:
        SESSIONS.revoke(token)
        raise HTTPException(401, "This account was disabled; sign in again")
    SESSIONS.update_user(token, user)
    return user


def current_user(user=Depends(signed_in_user)):
    if user.get("must_change_password"):
        raise HTTPException(403, "Change your password before continuing.")
    return user


MANAGER_ROLES = db.MANAGER_ROLES


def manager_user(user=Depends(current_user)):
    """Administrators and supervisors: returns, store-wide receipts and the Z report."""
    if user.get("role") not in MANAGER_ROLES:
        raise HTTPException(403, "Administrator or supervisor permission required")
    return user


def admin_user(user=Depends(current_user)):
    if user.get("role") != "admin":
        raise HTTPException(403, "Administrator permission required")
    return user


def row_dict(row):
    return dict(row) if row is not None else None


def product_image_from_payload(image):
    if not image:
        return None
    filename = Path(str(image.get("filename", ""))).name
    raw = image.get("data", "")
    if not filename or len(raw) > 12_000_000:
        raise HTTPException(400, "Invalid or oversized product image")
    try:
        data = base64.b64decode(raw, validate=True)
        tmp = IMAGE_DIR / ("upload_" + secrets.token_hex(8) + ".img")
        tmp.write_bytes(data)
        try:
            rel = save_product_image(str(tmp))
        finally:
            tmp.unlink(missing_ok=True)
        return rel
    except Exception as exc:
        raise HTTPException(400, f"Could not process product image: {exc}")


@app.get("/health")
def health():
    return {"status": "ok", "application": "Retail POS Central", "time": datetime.utcnow().isoformat() + "Z"}


@app.post("/auth/login")
def login(body: LoginBody):
    try:
        user = db.verify_login(body.username, body.password)
    except ValueError as exc:
        raise HTTPException(429, str(exc))
    if not user:
        raise HTTPException(401, "Invalid username or password")
    token = SESSIONS.create(user)
    return {"token": token, "user": user}


class UnlockBody(BaseModel):
    username: str
    password: str


@app.post("/auth/check")
def auth_check(body: LoginBody, user=Depends(current_user)):
    # Checks a password for a signed-in till without creating a session.
    try:
        checked = db.check_password(body.username, body.password)
    except ValueError as exc:
        raise HTTPException(429, str(exc))
    if not checked:
        raise HTTPException(401, "Invalid username or password")
    return checked


@app.post("/till/lock")
def till_lock(user=Depends(current_user)):
    db.log_till_lock(user["username"])
    return {"ok": True}


@app.post("/till/unlock")
def till_unlock(body: UnlockBody, user=Depends(current_user)):
    try:
        return {"unlocked_by": db.unlock_till(user["username"], body.username, body.password)}
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/auth/logout")
def logout(user=Depends(signed_in_user), authorization: str | None = Header(default=None)):
    SESSIONS.revoke(_bearer_token(authorization))
    return {"ok": True}


@app.post("/auth/change-password")
def change_password(body: PasswordChangeBody, user=Depends(signed_in_user),
                    authorization: str | None = Header(default=None)):
    try:
        db.change_own_password(user["username"], body.old_password, body.new_password)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    token = _bearer_token(authorization)
    SESSIONS.revoke_user(user["id"], keep=token)
    SESSIONS.update_user(token, {**user, "must_change_password": False})
    return {"ok": True}


@app.get("/settings/{key}")
def read_setting(key: str, user=Depends(current_user)):
    return {"value": db.get_setting(key, "")}


@app.put("/settings/{key}")
def write_setting(key: str, body: SettingBody, user=Depends(admin_user)):
    db.set_setting(key, body.value)
    return {"ok": True}


@app.get("/products")
def products(q: str = "", active_only: bool = True, user=Depends(current_user)):
    return [dict(r) for r in db.search_products(q, active_only)]


@app.get("/products/by-barcode")
def product_by_barcode(barcode: str, user=Depends(current_user)):
    row = db.find_product_by_barcode(barcode)
    return dict(row) if row else None


@app.get("/products/by-scale-code")
def product_by_scale_code(scale_code: str, user=Depends(current_user)):
    row = db.find_product_by_scale_code(scale_code)
    return dict(row) if row else None


@app.get("/products/sale-status")
def product_sale_status(code: str, user=Depends(current_user)):
    return db.product_sale_status(code)


@app.post("/products/{product_id}/sale-fix")
def product_sale_fix(product_id: int, body: SaleFixBody, user=Depends(current_user)):
    # A cashier needs a different manager's credentials; db.fix_product_for_sale checks them.
    try:
        return db.fix_product_for_sale(product_id, body.action, user["username"], body.quantity,
                                       body.approver or None, body.password or None)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/products/{product_id}")
def product_detail(product_id: int, user=Depends(current_user)):
    row = db.get_product(product_id)
    if not row:
        raise HTTPException(404, "Product not found")
    return dict(row)


@app.post("/products")
def add_product(body: ProductBody, user=Depends(admin_user)):
    image_path = product_image_from_payload(body.image)
    try:
        product_id = db.save_product(None, body.barcode or "", body.name, body.category, body.cost_price,
                                     body.price, body.stock, image_path, user["username"], body.scale_code, body.base_unit, body.tax_rate)
    except Exception as exc:
        if image_path:
            (IMAGE_DIR / Path(image_path).name).unlink(missing_ok=True)
        raise HTTPException(400, str(exc))
    return {"id": product_id}


@app.put("/products/{product_id}")
def update_product(product_id: int, body: ProductBody, user=Depends(admin_user)):
    image_path = product_image_from_payload(body.image)
    try:
        db.save_product(product_id, body.barcode or "", body.name, body.category, body.cost_price,
                        body.price, body.stock, image_path, user["username"], body.scale_code, body.base_unit, body.tax_rate)
    except Exception as exc:
        raise HTTPException(400, str(exc))
    return {"id": product_id}


@app.delete("/products/{product_id}")
def deactivate_product(product_id: int, user=Depends(admin_user)):
    db.delete_product(product_id)
    return {"ok": True}


@app.get("/media/{filename}")
def product_media(filename: str, user=Depends(current_user)):
    path = (IMAGE_DIR / Path(filename).name).resolve()
    try:
        path.relative_to(IMAGE_DIR.resolve())
    except ValueError:
        raise HTTPException(400, "Invalid media path")
    if not path.is_file():
        raise HTTPException(404, "Image not found")
    return FileResponse(path, media_type="image/jpeg")


@app.get("/dashboard")
def dashboard(low_stock_threshold: int = 5, user=Depends(current_user)):
    # Cashiers see their own sales totals and recent transactions, not store-wide revenue.
    own = user["username"] if user["role"] == "cashier" else None
    today, transactions, products_count, low, recent = db.dashboard_data(low_stock_threshold, cashier=own)
    return {"today_sales": today, "transactions": transactions, "products": products_count, "low": low, "recent": [dict(x) for x in recent]}


@app.get("/dashboard/admin")
def admin_dashboard(low_stock_threshold: int = 5, user=Depends(admin_user)):
    data = db.admin_dashboard_data(low_stock_threshold)
    return data


@app.get("/batches")
def batches(days: int = 30, user=Depends(admin_user)):
    return [dict(row) for row in db.list_product_batches(days)]


@app.post("/batches/{batch_id}/writeoff")
def batch_writeoff(batch_id: int, body: BatchWriteoffBody, user=Depends(admin_user)):
    try:
        db.writeoff_batch(batch_id, body.quantity, body.reason, user["username"])
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.get("/promotions")
def promotions(user=Depends(admin_user)):
    return db.list_promotions()


@app.post("/promotions")
@app.put("/promotions/{promotion_id}")
def save_promotion(body: PromotionBody, promotion_id: int | None = None, user=Depends(admin_user)):
    try:
        return db.save_promotion(body.model_dump(), user["username"], promotion_id)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.delete("/promotions/{promotion_id}", status_code=204)
def deactivate_promotion(promotion_id: int, user=Depends(admin_user)):
    db.deactivate_promotion(promotion_id, user["username"])


@app.post("/checkout/quote")
def quote_checkout(body: CheckoutBody, user=Depends(current_user)):
    if body.cashier != user["username"]:
        raise HTTPException(403, "Cashier identity mismatch")
    try:
        return db.quote_sale(body.cart, user["username"], body.customer_id, body.coupon)
    except (ValueError, TypeError, KeyError) as exc:
        raise HTTPException(400, str(exc))


@app.post("/checkout/price-approvals")
def approve_checkout_price(body: PriceApprovalBody, user=Depends(current_user)):
    try:
        token = db.approve_price_override(user["username"], body.product_id, body.quantity,
                                          body.unit_price, body.reason, body.approver, body.password,
                                          regular_price=body.regular_price)
        return {"approval_token": token}
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/sales")
def post_sale(body: SaleBody, user=Depends(current_user)):
    if body.cashier != user["username"]:
        raise HTTPException(403, "Cashier identity mismatch")
    try:
        sale_id, total, change = db.create_sale(
            body.cart, body.payment_method, body.cashier, body.amount_tendered, body.customer_id,
            body.coupon, body.expected_lines, require_shift=True,
            held_sale_id=body.held_sale_id, held_revision=body.held_revision,
            points_redeemed=body.points_redeemed,
        )
        return {"sale_id": sale_id, "total": total, "change_due": change}
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.get("/loyalty/quote")
def loyalty_quote(customer_id: int, total: float, user=Depends(current_user)):
    try:
        return db.loyalty_quote(customer_id, total)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/z-report")
def z_report(business_date: str = "", user=Depends(manager_user)):
    try:
        return db.get_z_report(business_date)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/z-report/close")
def close_z_report(body: ZReportCloseBody, user=Depends(manager_user)):
    try:
        return db.close_business_day(body.business_date, user["username"])
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/sales")
def sales(limit: int = 0, user=Depends(current_user)):
    rows = db.list_sales(limit or None)
    if user["role"] == "cashier":
        rows = [r for r in rows if r["cashier"] == user["username"]]
    return [dict(r) for r in rows]


@app.get("/receipts")
def receipts(sale_id: int | None = None, business_date: str = "", cashier: str = "",
             payment_method: str = "", before_id: int | None = None, user=Depends(current_user)):
    scope = None if user["role"] in MANAGER_ROLES else user["username"]
    try:
        return db.search_receipts(sale_id, business_date, cashier, payment_method, before_id,
                                  cashier_scope=scope)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/held-sales")
def held_sales(user=Depends(current_user)):
    return db.list_held_sales(user["username"])


@app.put("/held-sales/{hold_id}")
def save_held_cart(hold_id: str, body: HeldSaleBody, user=Depends(current_user)):
    try:
        return db.save_held_sale(hold_id, body.cart, user["username"], body.customer_id,
                                 body.coupon, body.note, body.revision)
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(400, str(exc))


@app.get("/held-sales/{hold_id}")
def resume_held_cart(hold_id: str, user=Depends(current_user)):
    try:
        return db.resume_held_sale(hold_id, user["username"])
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/sales/{sale_id}/items")
def get_sale_items(sale_id: int, user=Depends(current_user)):
    sale, items = db.sale_detail(sale_id)
    if not sale:
        raise HTTPException(404, "Sale not found")
    if user["role"] == "cashier" and sale["cashier"] != user["username"]:
        raise HTTPException(403, "Not your sale")
    return [dict(x) for x in items]


@app.get("/sales/{sale_id}/detail")
def get_sale_detail(sale_id: int, user=Depends(current_user)):
    sale, items = db.sale_detail(sale_id)
    if not sale:
        raise HTTPException(404, "Sale not found")
    if user["role"] == "cashier" and sale["cashier"] != user["username"]:
        raise HTTPException(403, "Not your sale")
    return {"sale": dict(sale), "items": [dict(x) for x in items]}


@app.get("/inventory")
def inventory(q: str = "", user=Depends(admin_user)):
    return [dict(r) for r in db.list_inventory(q)]


@app.post("/inventory/{product_id}/adjust")
def inventory_adjust(product_id: int, body: StockBody, user=Depends(admin_user)):
    try:
        db.adjust_stock(product_id, body.quantity, body.note, user["username"])
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.get("/products/{product_id}/units")
def product_units(product_id: int, user=Depends(admin_user)):
    if not db.get_product(product_id): raise HTTPException(404, "Product not found")
    return [dict(row) for row in db.list_product_units(product_id)]

@app.post("/products/{product_id}/units")
def add_product_unit(product_id: int, body: ProductUnitBody, user=Depends(admin_user)):
    try:
        unit_id = db.save_product_unit(product_id, body.unit_name, body.conversion_factor, body.barcode, user["username"])
        return {"id": unit_id}
    except Exception as exc:
        raise HTTPException(400, str(exc))

@app.delete("/product-units/{unit_id}")
def remove_product_unit(unit_id: int, body: StocktakeActionBody, user=Depends(admin_user)):
    try:
        db.delete_product_unit(unit_id, user["username"])
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(400, str(exc))

@app.get("/stocktakes/resolve-code")
def stocktake_resolve_code(code: str, user=Depends(admin_user)):
    result = db.resolve_stocktake_code(code)
    return result

@app.get("/stocktakes")
def stocktakes(limit: int = 100, user=Depends(admin_user)):
    return [dict(row) for row in db.list_stocktakes(limit)]

@app.post("/stocktakes")
def stocktake_create(body: StocktakeCreateBody, user=Depends(admin_user)):
    try:
        return {"id": db.create_stocktake(user["username"], body.notes)}
    except Exception as exc:
        raise HTTPException(400, str(exc))

@app.get("/stocktakes/{session_id}/lines")
def stocktake_get_lines(session_id: int, user=Depends(admin_user)):
    return [dict(row) for row in db.stocktake_lines(session_id)]

@app.post("/stocktakes/{session_id}/counts")
def stocktake_count(session_id: int, body: StocktakeCountBody, user=Depends(admin_user)):
    try:
        return db.record_stocktake_count(session_id, body.product_id, body.unit_id, body.quantity, user["username"], body.replace)
    except Exception as exc:
        raise HTTPException(400, str(exc))

@app.post("/stocktakes/{session_id}/approve")
def stocktake_approve(session_id: int, body: StocktakeActionBody, user=Depends(admin_user)):
    try:
        return db.approve_stocktake(session_id, user["username"])
    except Exception as exc:
        raise HTTPException(400, str(exc))

@app.post("/stocktakes/{session_id}/cancel")
def stocktake_cancel(session_id: int, body: StocktakeActionBody, user=Depends(admin_user)):
    try:
        db.cancel_stocktake(session_id, user["username"])
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(400, str(exc))

@app.get("/users")
def users(user=Depends(admin_user)):
    return [dict(r) for r in db.list_users()]


@app.get("/users/{user_id}")
def user_detail(user_id: int, user=Depends(admin_user)):
    row = db.get_user(user_id)
    if not row:
        raise HTTPException(404, "User not found")
    data = dict(row)
    data.pop("password_hash", None)
    return data


@app.post("/users")
def add_user(body: UserBody, user=Depends(admin_user)):
    try:
        db.create_user(body.username, body.password, body.role)
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.patch("/users/{user_id}")
def update_user(user_id: int, body: ActiveBody, user=Depends(admin_user)):
    if user_id == user["id"] and not body.active:
        raise HTTPException(400, "Cannot disable the account currently in use")
    db.set_user_active(user_id, body.active)
    if not body.active:
        SESSIONS.revoke_user(user_id)
    return {"ok": True}


@app.post("/users/{user_id}/reset-password")
def reset_password(user_id: int, body: PasswordBody, user=Depends(admin_user)):
    try:
        db.reset_user_password(user_id, body.password)
        SESSIONS.revoke_user(user_id)
        return {"ok": True}
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.get("/customers")
def customers(q: str = "", user=Depends(current_user)):
    return [dict(r) for r in db.list_customers(q)]


@app.post("/customers")
def add_customer(body: CustomerBody, user=Depends(admin_user)):
    try:
        return {"id": db.create_customer(body.name, body.phone, body.email)}
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.get("/suppliers")
def suppliers(user=Depends(admin_user)):
    return [dict(r) for r in db.list_suppliers()]


@app.post("/suppliers")
def add_supplier(body: SupplierBody, user=Depends(admin_user)):
    try:
        return {"id": db.create_supplier(body.name, body.contact_name, body.phone, body.email, body.address)}
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.post("/suppliers/{supplier_id}/payments")
def supplier_payment(supplier_id: int, body: SupplierPaymentBody, user=Depends(admin_user)):
    try:
        payment_id = db.record_supplier_payment(supplier_id, body.amount, body.note, user["username"])
        return {"id": payment_id}
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.get("/purchases")
def purchases(limit: int = 200, user=Depends(admin_user)):
    return [dict(r) for r in db.list_purchases(limit)]


@app.post("/purchases")
def purchase_receive(body: PurchaseBody, user=Depends(admin_user)):
    try:
        pid, total = db.receive_purchase(body.supplier_id, body.lines, user["username"], body.paid_amount)
        return {"purchase_id": pid, "total": total}
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.get("/delivery-notes/suppliers")
def delivery_note_suppliers(user=Depends(manager_user)):
    return db.supplier_names()


@app.get("/delivery-notes")
def delivery_notes(limit: int = 100, user=Depends(manager_user)):
    return [dict(r) for r in db.list_delivery_notes(limit)]


@app.post("/delivery-notes")
def delivery_note_receive(body: DeliveryNoteBody, user=Depends(manager_user)):
    # Supervisors and administrators receive goods against a delivery note; nothing is paid here.
    if not body.delivery_note.strip():
        raise HTTPException(400, "Enter the delivery note number.")
    try:
        pid, total = db.receive_purchase(body.supplier_id, body.lines, user["username"], 0, body.delivery_note)
        return {"purchase_id": pid, "total": total}
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/drawer/open")
def drawer_open(body: DrawerOpenBody, user=Depends(current_user)):
    try:
        return db.record_drawer_open(user["username"], user["role"], body.reason, body.approver or None, body.password or None)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get("/shifts/active")
def shift_active(cashier: str, user=Depends(current_user)):
    if user["role"] == "cashier" and cashier != user["username"]:
        raise HTTPException(403, "Cashier identity mismatch")
    row = db.active_shift(cashier)
    return dict(row) if row else None


@app.post("/shifts/open")
def shift_open(body: ShiftOpenBody, user=Depends(current_user)):
    if user["role"] != "admin" and body.cashier != user["username"]:
        raise HTTPException(403, "Cashier identity mismatch")
    try:
        return {"shift_id": db.open_cash_shift(body.cashier, body.opening_cash)}
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.post("/shifts/movement")
def shift_movement(body: ShiftMovementBody, user=Depends(current_user)):
    if user["role"] != "admin" and body.cashier != user["username"]:
        raise HTTPException(403, "Cashier identity mismatch")
    try:
        return {"shift_id": db.cash_movement(body.cashier, body.movement_type, body.amount, body.note)}
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.post("/shifts/close")
def shift_close(body: ShiftCloseBody, user=Depends(current_user)):
    if user["role"] == "cashier" and body.cashier != user["username"]:
        raise HTTPException(403, "Cashier identity mismatch")
    try:
        return db.close_cash_shift(body.cashier, body.counted_cash)
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.get("/shifts/{shift_id}/summary")
def shift_summary(shift_id: int, user=Depends(current_user)):
    result = db.cash_shift_summary(shift_id)
    if not result:
        raise HTTPException(404, "Shift not found")
    if user["role"] == "cashier" and result["shift"]["cashier"] != user["username"]:
        raise HTTPException(403, "Not your shift")
    result["shift"] = dict(result["shift"])
    return result


@app.get("/shifts")
def shifts(limit: int = 200, user=Depends(current_user)):
    rows = db.list_cash_shifts(limit)
    if user["role"] == "cashier":
        rows = [r for r in rows if r["cashier"] == user["username"]]
    return [dict(r) for r in rows]


@app.post("/returns")
def post_return(body: ReturnBody, user=Depends(manager_user)):
    try:
        rid, refund = db.process_return(body.sale_item_id, body.quantity, body.restock, user["username"], body.reason, body.refund_method)
        return {"return_id": rid, "refund": refund}
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.get("/returns")
def returns(limit: int = 200, user=Depends(manager_user)):
    return [dict(r) for r in db.list_returns(limit)]


@app.get("/returns/quote")
def return_quote(sale_item_id: int, quantity: float, user=Depends(current_user)):
    scope = None if user["role"] in MANAGER_ROLES else user["username"]
    try:
        return db.quote_return(sale_item_id, quantity, cashier_scope=scope)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/returns/approved")
def approved_return(body: ApprovedReturnBody, user=Depends(current_user)):
    if user["role"] != "cashier":
        raise HTTPException(403, "Supervisor approval is for cashier returns.")
    try:
        rid, refund = db.process_approved_return(
            body.sale_item_id, body.quantity, body.restock, user["username"], body.reason,
            body.refund_method, body.approver, body.password, body.expected_refund,
            body.expected_returned_quantity,
        )
        return {"return_id": rid, "refund": refund}
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.post("/expenses")
def expense_add(body: ExpenseBody, user=Depends(admin_user)):
    try:
        return {"id": db.add_expense(body.category, body.description, body.amount, user["username"])}
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.get("/expenses")
def expenses(limit: int = 500, user=Depends(admin_user)):
    return [dict(r) for r in db.list_expenses(limit)]


@app.get("/reports/financial")
def financial_report(start_date: str = "", end_date: str = "", user=Depends(admin_user)):
    try:
        return db.financial_summary(start_date or None, end_date or None)
    except Exception as exc:
        raise HTTPException(400, str(exc))


@app.get("/activity")
def activity(limit: int = 500, user=Depends(admin_user)):
    return [dict(r) for r in db.activity_log(limit)]


@app.get("/backup")
def backup(user=Depends(admin_user)):
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    snapshot = BACKUP_DIR / f"server_snapshot_{secrets.token_hex(5)}.db"
    db.backup_database(snapshot)
    def cleanup():
        snapshot.unlink(missing_ok=True)
    return FileResponse(snapshot, filename="retail_pos_server_backup.db", media_type="application/octet-stream", background=BackgroundTask(cleanup))


@app.get("/backups/status")
def backup_status(user=Depends(admin_user)):
    return db.backup_status()


@app.post("/backups/run")
def run_backup(user=Depends(admin_user)):
    return db.run_verified_backup("manual", user["username"])


@app.post("/backups/startup")
def startup_backup(user=Depends(admin_user)):
    return db.maybe_startup_backup(user["username"])
