"""
Page routes - Serve HTML templates
"""
from collections import Counter
from datetime import datetime

from fastapi import APIRouter, Request, HTTPException, Form
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from backend.database import SessionLocal
from backend.models import Order, OrderItem, Payment, User

router = APIRouter(tags=["pages"])

# Templates will be set by app initialization
templates: Jinja2Templates | None = None


def set_templates(tmpl: Jinja2Templates):
    """Set templates after app initialization."""
    global templates
    templates = tmpl


@router.get("/", response_class=HTMLResponse)
def login_page(request: Request):
    """Serve login page."""
    return templates.TemplateResponse(request, "login.html")


@router.get("/register", response_class=HTMLResponse)
def register_page(request: Request):
    """Serve registration page."""
    return templates.TemplateResponse(request, "register.html")


@router.get("/site", response_class=HTMLResponse)
def site(request: Request):
    """Serve main shopping page."""
    return templates.TemplateResponse(request, "index.html")


@router.get("/scan", response_class=HTMLResponse)
def scan_page(request: Request):
    """Serve live scanner page."""
    return templates.TemplateResponse(request, "scan.html")


@router.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request):
    """Serve dashboard page."""
    return templates.TemplateResponse(request, "dashboard.html")


@router.get("/profile", response_class=HTMLResponse)
def profile_page(request: Request):
    """Serve profile page with user details and order summary."""
    db = SessionLocal()
    try:
        profile_message = {
            "type": "success" if request.query_params.get("updated") == "1" else "error" if request.query_params.get("error") else None,
            "text": "Profile updated successfully." if request.query_params.get("updated") == "1" else "Unable to update profile. Username or email may already exist." if request.query_params.get("error") else "",
        }

        profile_user = db.query(User).filter(User.id == 1).first()
        if not profile_user:
            profile_user = db.query(User).order_by(User.id.asc()).first()

        if not profile_user:
            return templates.TemplateResponse(
                request,
                "profile.html",
                {
                    "request": request,
                    "profile": None,
                    "stats": {
                        "total_orders": 0,
                        "paid_orders": 0,
                        "total_spent": 0.0,
                    },
                    "customer_details": {
                        "member_since": "-",
                        "last_order": "-",
                        "primary_payment": "-",
                        "loyalty_tier": "Starter",
                        "account_status": "Active",
                    },
                    "profile_message": profile_message,
                    "recent_orders": [],
                },
            )

        user_orders = (
            db.query(Order)
            .filter(Order.user_id == profile_user.id)
            .order_by(Order.created_at.desc())
            .all()
        )

        paid_orders = 0
        total_spent = 0.0
        recent_orders = []
        method_counter: Counter[str] = Counter()

        # Compute profile totals across the full order history.
        for order in user_orders:
            payment = (
                db.query(Payment)
                .filter(Payment.order_id == order.id)
                .order_by(Payment.id.desc())
                .first()
            )
            status = (payment.status if payment else order.status) or "pending"
            amount = round(float(order.total_amount or 0.0), 2)

            if str(status).lower() in {"paid", "completed"}:
                paid_orders += 1
                if payment and payment.amount is not None:
                    total_spent += round(float(payment.amount), 2)
                else:
                    total_spent += amount

            source_method = (payment.method if payment else order.payment_method) or ""
            normalized_method = str(source_method).strip().upper()
            if normalized_method and normalized_method != "-":
                method_counter[normalized_method] += 1

        member_since_dt = user_orders[-1].created_at if user_orders else None
        last_order_dt = user_orders[0].created_at if user_orders else None
        primary_payment = method_counter.most_common(1)[0][0] if method_counter else "-"

        if total_spent >= 10000:
            loyalty_tier = "Platinum"
        elif total_spent >= 5000:
            loyalty_tier = "Gold"
        elif total_spent >= 1000:
            loyalty_tier = "Silver"
        else:
            loyalty_tier = "Starter"

        # Show only the latest few orders in the profile table.
        for order in user_orders[:5]:
            payment = (
                db.query(Payment)
                .filter(Payment.order_id == order.id)
                .order_by(Payment.id.desc())
                .first()
            )
            status = (payment.status if payment else order.status) or "pending"
            method = (payment.method if payment else order.payment_method) or "-"
            amount = round(float(order.total_amount or 0.0), 2)

            recent_orders.append(
                {
                    "id": order.id,
                    "created_at": order.created_at,
                    "amount": amount,
                    "status": str(status).title(),
                    "method": str(method).upper(),
                }
            )

        return templates.TemplateResponse(
            request,
            "profile.html",
            {
                "request": request,
                "profile": {
                    "id": profile_user.id,
                    "username": profile_user.username,
                    "email": profile_user.email,
                },
                "stats": {
                    "total_orders": len(user_orders),
                    "paid_orders": paid_orders,
                    "total_spent": round(total_spent, 2),
                },
                "customer_details": {
                    "member_since": member_since_dt.strftime("%d %b %Y") if member_since_dt else "-",
                    "last_order": last_order_dt.strftime("%d %b %Y") if last_order_dt else "-",
                    "primary_payment": primary_payment,
                    "loyalty_tier": loyalty_tier,
                    "account_status": "Active",
                },
                "profile_message": profile_message,
                "recent_orders": recent_orders,
            },
        )
    finally:
        db.close()


@router.post("/profile/update")
def update_profile(username: str = Form(...), email: str = Form(...)):
    """Update profile name and email for the current user."""
    db = SessionLocal()
    try:
        current_user = db.query(User).filter(User.id == 1).first()
        if not current_user:
            current_user = db.query(User).order_by(User.id.asc()).first()

        if not current_user:
            return RedirectResponse("/profile?error=notfound", status_code=303)

        username = (username or "").strip()
        email = (email or "").strip().lower()

        if not username or not email:
            return RedirectResponse("/profile?error=invalid", status_code=303)

        username_exists = (
            db.query(User)
            .filter(User.username == username, User.id != current_user.id)
            .first()
        )
        email_exists = (
            db.query(User)
            .filter(User.email == email, User.id != current_user.id)
            .first()
        )

        if username_exists or email_exists:
            return RedirectResponse("/profile?error=duplicate", status_code=303)

        current_user.username = username
        current_user.email = email
        db.commit()
        return RedirectResponse("/profile?updated=1", status_code=303)
    except Exception:
        db.rollback()
        return RedirectResponse("/profile?error=save", status_code=303)
    finally:
        db.close()


@router.get("/orders", response_class=HTMLResponse)
def orders_page(request: Request):
    """Serve orders history page for the current user session."""
    db = SessionLocal()
    try:
        orders = (
            db.query(Order)
            .filter(Order.user_id == 1)
            .order_by(Order.created_at.desc())
            .all()
        )

        # Fallback for legacy rows without user_id.
        if not orders:
            orders = (
                db.query(Order)
                .order_by(Order.created_at.desc())
                .all()
            )

        order_rows = []
        for order in orders:
            payment = (
                db.query(Payment)
                .filter(Payment.order_id == order.id)
                .order_by(Payment.id.desc())
                .first()
            )
            item_count = (
                db.query(OrderItem)
                .filter(OrderItem.order_id == order.id)
                .count()
            )

            payment_method = "-"
            if payment and payment.method:
                payment_method = payment.method.upper()
            elif order.payment_method:
                payment_method = str(order.payment_method).upper()

            payment_status = "Pending"
            if payment and payment.status:
                payment_status = str(payment.status).title()
            elif order.status:
                payment_status = str(order.status).title()

            order_rows.append(
                {
                    "id": order.id,
                    "created_at": order.created_at,
                    "total_amount": round(float(order.total_amount or 0.0), 2),
                    "item_count": item_count,
                    "payment_method": payment_method,
                    "payment_status": payment_status,
                }
            )

        return templates.TemplateResponse(
            request,
            "orders.html",
            {
                "request": request,
                "orders": order_rows,
            },
        )
    finally:
        db.close()


@router.post("/orders/delete")
def delete_order(order_id: int = Form(...)):
    """Delete an order and its related payment/order-item rows."""
    db = SessionLocal()
    try:
        order = db.query(Order).filter(Order.id == order_id).first()
        if not order:
            return RedirectResponse("/orders", status_code=303)

        # In this app, profile and orders are currently scoped to user_id=1.
        if order.user_id not in (None, 1):
            return RedirectResponse("/orders", status_code=303)

        db.query(Payment).filter(Payment.order_id == order_id).delete(synchronize_session=False)
        db.query(OrderItem).filter(OrderItem.order_id == order_id).delete(synchronize_session=False)
        db.query(Order).filter(Order.id == order_id).delete(synchronize_session=False)
        db.commit()
        return RedirectResponse("/orders", status_code=303)
    except Exception:
        db.rollback()
        return RedirectResponse("/orders", status_code=303)
    finally:
        db.close()


@router.get("/payment", response_class=HTMLResponse)
def payment_page(request: Request):
    """Serve payment page."""
    return templates.TemplateResponse(request, "payment.html")


@router.get("/payment-success", response_class=HTMLResponse)
def payment_success(request: Request, order_id: int | None = None, session_id: str | None = None):
    """Serve payment success page."""
    context = {
        "request": request,
        "order_id": "-",
        "invoice_no": "-",
        "invoice_date": "-",
        "customer_name": "SmartRetail Customer",
        "customer_email": "-",
        "item_count": 0,
        "amount": "0.00",
        "subtotal": "0.00",
        "tax": "0.00",
        "grand_total": "0.00",
        "payment_method": "-",
        "status": "Completed",
        "ordered_items": [],
        "bill_download_url": None,
    }

    if order_id is None:
        return templates.TemplateResponse(request, "success.html", context)

    db = SessionLocal()
    try:
        order = db.query(Order).filter(Order.id == order_id).first()
        if not order:
            return templates.TemplateResponse(request, "success.html", context)

        order_user = None
        if order.user_id:
            order_user = db.query(User).filter(User.id == order.user_id).first()

        if not order_user:
            order_user = db.query(User).filter(User.id == 1).first()

        payment = (
            db.query(Payment)
            .filter(Payment.order_id == order_id)
            .order_by(Payment.id.desc())
            .first()
        )

        items = (
            db.query(OrderItem)
            .filter(OrderItem.order_id == order_id)
            .order_by(OrderItem.id.asc())
            .all()
        )

        ordered_items = [
            {
                "name": item.product_name,
                "quantity": item.quantity,
                "price": float(item.price),
                "total": round(float(item.price) * int(item.quantity), 2),
            }
            for item in items
        ]
        subtotal = round(sum(item["total"] for item in ordered_items), 2)
        tax = round(subtotal * 0.05, 2)
        grand_total = round(subtotal + tax, 2)

        method = "-"
        status = "Completed"
        if payment:
            method = (payment.method or "-").upper()
            status = (payment.status or "completed").title()
        elif order.payment_method:
            method = order.payment_method.upper()

        context.update(
            {
                "order_id": order.id,
                "invoice_no": f"SR-{order.id:06d}",
                "invoice_date": order.created_at.strftime("%d %b %Y, %I:%M %p") if order.created_at else "-",
                "customer_name": (order_user.username if order_user and order_user.username else "SmartRetail Customer"),
                "customer_email": (order_user.email if order_user and order_user.email else "-"),
                "item_count": sum(int(item.quantity or 0) for item in items),
                "amount": f"{float(order.total_amount or 0.0):.2f}",
                "subtotal": f"{subtotal:.2f}",
                "tax": f"{tax:.2f}",
                "grand_total": f"{grand_total:.2f}",
                "payment_method": method,
                "status": status,
                "ordered_items": ordered_items,
                "bill_download_url": f"/payment-success/bill?order_id={order.id}",
            }
        )

        return templates.TemplateResponse(request, "success.html", context)
    finally:
        db.close()


@router.get("/payment-success/bill", response_class=PlainTextResponse)
def download_bill(order_id: int):
    """Download a plain-text bill for a completed order."""
    db = SessionLocal()
    try:
        order = db.query(Order).filter(Order.id == order_id).first()
        if not order:
            raise HTTPException(status_code=404, detail="Order not found")

        items = (
            db.query(OrderItem)
            .filter(OrderItem.order_id == order_id)
            .order_by(OrderItem.id.asc())
            .all()
        )
        if not items:
            raise HTTPException(status_code=404, detail="No order items found")

        subtotal = round(sum(float(item.price) * int(item.quantity) for item in items), 2)
        tax = round(subtotal * 0.05, 2)
        grand_total = round(subtotal + tax, 2)
        method = (order.payment_method or "-").upper()

        lines = [
            "SMARTRETAIL - TAX INVOICE",
            "=" * 36,
            f"Order ID: {order.id}",
            f"Date: {datetime.utcnow().strftime('%Y-%m-%d %H:%M:%S')} UTC",
            f"Payment Method: {method}",
            f"Order Status: {(order.status or 'pending').title()}",
            "-" * 36,
            "Items:",
        ]

        for idx, item in enumerate(items, start=1):
            line_total = round(float(item.price) * int(item.quantity), 2)
            lines.append(
                f"{idx}. {item.product_name} | Qty {item.quantity} | INR {float(item.price):.2f} | INR {line_total:.2f}"
            )

        lines.extend(
            [
                "-" * 36,
                f"Subtotal: INR {subtotal:.2f}",
                f"Tax (5%): INR {tax:.2f}",
                f"Grand Total: INR {grand_total:.2f}",
                "=" * 36,
                "Thank you for shopping with SmartRetail!",
            ]
        )

        content = "\n".join(lines)
        headers = {
            "Content-Disposition": f'attachment; filename="smartretail_bill_order_{order.id}.txt"'
        }
        return PlainTextResponse(content=content, headers=headers)
    finally:
        db.close()
