"""Payment routes - Stripe/COD checkout integration."""

import json
import threading
import time
from hashlib import sha1

from fastapi import APIRouter, Form, Request

from backend.database import SessionLocal
from backend.models import Order, OrderItem, Payment
from backend.services.cart import get_cart_data
from backend.services.payment import (
    gateway_checkout_minimum_inr,
    normalize_payment_method,
)
from backend.services.stripe import (
    create_stripe_checkout_session,
    get_stripe_checkout_session,
)

router = APIRouter(prefix="/api/payment", tags=["payment"])

_CHECKOUT_CACHE_TTL_SECONDS = 45
_checkout_cache = {}
_checkout_cache_lock = threading.Lock()


def _cleanup_checkout_cache(now: float):
    expired_keys = [
        key for key, value in _checkout_cache.items()
        if (now - value.get("created_at", 0.0)) > _CHECKOUT_CACHE_TTL_SECONDS
    ]
    for key in expired_keys:
        _checkout_cache.pop(key, None)


def _cart_fingerprint(items, payment_method: str, upi_id: str = "") -> str:
    normalized_items = []
    for item in items:
        normalized_items.append({
            "name": str(item.get("name", "")).strip(),
            "category": str(item.get("category", "")).strip(),
            "price": round(float(item.get("price", 0.0)), 2),
            "qty": int(item.get("qty", 0)),
            "weight": round(float(item.get("weight", 0.0)), 3),
        })

    payload = {
        "payment_method": payment_method,
        "upi_id": (upi_id or "").strip().lower(),
        "items": sorted(normalized_items, key=lambda value: (value["name"], value["price"], value["qty"]))
    }
    return sha1(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()


def _sanitize_cart_items(items):
    sanitized = []
    for item in items:
        try:
            qty = int(item.get("qty", 0))
            price = round(float(item.get("price", 0.0)), 2)
            weight = round(float(item.get("weight", 0.0)), 3)
        except (TypeError, ValueError):
            continue

        if qty <= 0 or price <= 0:
            continue

        sanitized.append({
            "name": str(item.get("name", "Unknown")).strip() or "Unknown",
            "category": str(item.get("category", "General")).strip() or "General",
            "price": price,
            "qty": qty,
            "weight": max(0.0, weight),
        })

    return sanitized


def _calculate_totals(items):
    subtotal = round(sum(item["price"] * item["qty"] for item in items), 2)
    tax = round(subtotal * 0.05, 2)
    total_amount = round(subtotal + tax, 2)
    minimum_charge_applied = False
    minimum_adjustment = 0.0

    return {
        "subtotal": subtotal,
        "tax": tax,
        "total_amount": total_amount,
        "minimum_charge_applied": minimum_charge_applied,
        "minimum_adjustment": minimum_adjustment,
    }


def _create_checkout_from_cart(request: Request, payment_method: str = "card", upi_id: str = ""):
    db = SessionLocal()
    try:
        cart = get_cart_data()
        items = _sanitize_cart_items(cart.get("items", []))
        normalized_method = normalize_payment_method(payment_method)
        upi_id = (upi_id or "").strip()

        if not items:
            return {"error": "Cart is empty"}

        totals = _calculate_totals(items)
        total_amount = totals["total_amount"]
        base_url = str(request.base_url).rstrip("/")

        charge_amount = total_amount
        minimum_floor = gateway_checkout_minimum_inr(normalized_method)
        minimum_charge_applied = False
        minimum_adjustment = 0.0

        if normalized_method != "cash" and charge_amount < minimum_floor:
            minimum_adjustment = round(minimum_floor - charge_amount, 2)
            charge_amount = round(minimum_floor, 2)
            minimum_charge_applied = True

        if normalized_method == "cash":
            fingerprint = _cart_fingerprint(items, normalized_method, upi_id)
            now = time.time()

            with _checkout_cache_lock:
                _cleanup_checkout_cache(now)
                cached = _checkout_cache.get(fingerprint)

            if cached:
                return {
                    "checkout_url": cached["checkout_url"],
                    "order_id": cached["order_id"],
                    "minimum_charge_applied": False,
                    "minimum_adjustment": 0.0,
                    "total_amount": cached["total_amount"],
                    "payment_completed": True,
                    "reused_session": True,
                }

            order = Order(
                user_id=1,
                total_amount=charge_amount,
                status="paid",
                payment_method=normalized_method,
            )
            db.add(order)
            db.flush()

            for item in items:
                db.add(OrderItem(
                    order_id=order.id,
                    product_name=item["name"],
                    product_category=item["category"],
                    price=item["price"],
                    quantity=item["qty"],
                    weight=item["weight"],
                ))

            payment_record = Payment(
                order_id=order.id,
                amount=charge_amount,
                method=normalized_method,
                status="completed",
                transaction_id=f"cash-{order.id}",
            )
            payment_record.payment_data = json.dumps({
                "payment_method": normalized_method,
                "payment_type": "manual",
                "upi_id": upi_id,
                "cart_fingerprint": fingerprint,
                "subtotal": totals["subtotal"],
                "tax": totals["tax"],
                "total_amount": charge_amount,
                "minimum_charge_applied": minimum_charge_applied,
                "minimum_adjustment": minimum_adjustment,
            })
            db.add(payment_record)
            db.commit()

            checkout_url = f"{base_url}/payment-success?order_id={order.id}"

            with _checkout_cache_lock:
                _checkout_cache[fingerprint] = {
                    "checkout_url": checkout_url,
                    "order_id": order.id,
                    "minimum_charge_applied": minimum_charge_applied,
                    "minimum_adjustment": minimum_adjustment,
                    "total_amount": charge_amount,
                    "payment_completed": True,
                    "created_at": now,
                }

            return {
                "checkout_url": checkout_url,
                "order_id": order.id,
                "minimum_charge_applied": minimum_charge_applied,
                "minimum_adjustment": minimum_adjustment,
                "total_amount": charge_amount,
                "payment_completed": True,
                "reused_session": False,
            }

        order = Order(
            user_id=1,
            total_amount=charge_amount,
            status="pending",
            payment_method=normalized_method,
        )
        db.add(order)
        db.flush()

        for item in items:
            db.add(OrderItem(
                order_id=order.id,
                product_name=item["name"],
                product_category=item["category"],
                price=item["price"],
                quantity=item["qty"],
                weight=item["weight"],
            ))

        # Create Stripe checkout session
        success_url = f"{base_url}/payment-success?order_id={order.id}&session_id={{CHECKOUT_SESSION_ID}}"
        cancel_url = f"{base_url}/payment-cancel?order_id={order.id}"
        
        try:
            stripe_session = create_stripe_checkout_session(
                amount=charge_amount,
                order_id=order.id,
                success_url=success_url,
                cancel_url=cancel_url,
                payment_method=normalized_method,
            )
        except Exception as exc:
            db.rollback()
            return {
                "error": "Failed to create Stripe checkout session",
                "message": str(exc),
            }

        if not stripe_session:
            db.rollback()
            return {
                "error": "Failed to create Stripe checkout session",
            }

        payment_record = Payment(
            order_id=order.id,
            amount=charge_amount,
            method=normalized_method,
            status="pending",
            transaction_id=stripe_session.get("id"),
        )
        payment_record.payment_data = json.dumps({
            "provider": "stripe",
            "stripe_session_id": stripe_session.get("id"),
            "payment_method": normalized_method,
            "minimum_charge_applied": minimum_charge_applied,
            "minimum_adjustment": minimum_adjustment,
            "subtotal": totals["subtotal"],
            "tax": totals["tax"],
            "total_amount": charge_amount,
        })
        db.add(payment_record)
        db.commit()

        return {
            "payment_provider": "stripe",
            "order_id": order.id,
            "minimum_charge_applied": minimum_charge_applied,
            "minimum_adjustment": minimum_adjustment,
            "total_amount": charge_amount,
            "stripe": {
                "session_id": stripe_session.get("id"),
                "checkout_url": stripe_session.get("url"),
            },
        }
    except Exception as exc:
        db.rollback()
        return {"error": str(exc)}
    finally:
        db.close()


@router.post("/checkout-from-cart")
def checkout_from_cart(
    request: Request,
    payment_method: str = Form(default="upi"),
    upi_id: str = Form(default=""),
):
    return _create_checkout_from_cart(request=request, payment_method=payment_method, upi_id=upi_id)


@router.post("/stripe-checkout")
def create_stripe_checkout(
    order_id: int = Form(...),
    success_url: str = Form(default=""),
    cancel_url: str = Form(default=""),
    payment_method: str = Form(default="card"),
):
    db = SessionLocal()
    try:
        order = db.query(Order).filter(Order.id == order_id).first()
        if not order:
            return {"error": "Order not found"}

        normalized_method = normalize_payment_method(payment_method)
        if normalized_method == "cash":
            return {"error": "Cash orders do not require online checkout"}

        charge_amount = round(float(order.total_amount or 0.0), 2)
        minimum_floor = gateway_checkout_minimum_inr(normalized_method)
        if charge_amount < minimum_floor:
            charge_amount = round(minimum_floor, 2)

        if not success_url:
            success_url = f"/payment-success?order_id={order_id}"
        if not cancel_url:
            cancel_url = f"/payment-cancel?order_id={order_id}"

        try:
            stripe_session = create_stripe_checkout_session(
                amount=charge_amount,
                order_id=order_id,
                success_url=success_url,
                cancel_url=cancel_url,
                payment_method=normalized_method,
            )
        except Exception as exc:
            return {
                "error": "Failed to create Stripe checkout session",
                "message": str(exc),
            }

        if not stripe_session:
            return {
                "error": "Failed to create Stripe checkout session",
            }

        return {
            "provider": "stripe",
            "stripe": {
                "session_id": stripe_session.get("id"),
                "checkout_url": stripe_session.get("url"),
            },
        }
    finally:
        db.close()


@router.get("/session/{session_id}")
def get_session(session_id: str):
    """Retrieve Stripe checkout session details."""
    try:
        session = get_stripe_checkout_session(session_id)
        if not session:
            return {"error": "Stripe session not found"}
        
        return {
            "session_id": session.get("id"),
            "payment_status": session.get("payment_status"),
            "customer_email": session.get("customer_email"),
            "metadata": session.get("metadata"),
        }
    except Exception as e:
        return {
            "error": "Failed to retrieve Stripe session",
            "message": str(e),
        }


@router.post("/process")
def process_payment(
    order_id: int = Form(...),
    amount: float = Form(...),
    method: str = Form(default="upi")
):
    db = SessionLocal()
    try:
        order = db.query(Order).filter(Order.id == order_id).first()
        if not order:
            return {"error": "Order not found"}

        normalized_method = normalize_payment_method(method)
        expected_amount = round(float(order.total_amount or 0.0), 2)
        received_amount = round(float(amount or 0.0), 2)
        if expected_amount <= 0:
            return {"error": "Invalid order amount"}

        if abs(received_amount - expected_amount) > 0.01:
            return {
                "error": "Amount mismatch",
                "expected_amount": expected_amount,
                "received_amount": received_amount,
            }

        existing_completed = (
            db.query(Payment)
            .filter(Payment.order_id == order_id, Payment.status == "completed")
            .first()
        )
        if existing_completed:
            return {
                "success": True,
                "payment_id": existing_completed.id,
                "order_id": order_id,
                "already_processed": True,
            }

        payment = Payment(
            order_id=order_id,
            amount=expected_amount,
            method=normalized_method,
            status="completed",
        )
        db.add(payment)

        order.status = "paid"
        order.payment_method = normalized_method
        db.commit()

        return {
            "success": True,
            "payment_id": payment.id,
            "order_id": order_id,
        }
    except Exception as exc:
        db.rollback()
        return {"error": str(exc)}
    finally:
        db.close()


@router.post("/stripe-verify")
def stripe_verify(
    request: Request,
    order_id: int = Form(...),
    session_id: str = Form(...),
):
    """Verify Stripe payment completion."""
    db = SessionLocal()
    try:
        order = db.query(Order).filter(Order.id == order_id).first()
        if not order:
            return {"error": "Order not found"}

        # Retrieve session details from Stripe
        session = get_stripe_checkout_session(session_id)
        if not session:
            return {"error": "Stripe session not found"}

        # Check payment status
        payment_status = session.get("payment_status")
        if payment_status != "paid":
            return {"error": "Payment not completed", "status": payment_status}

        payment = (
            db.query(Payment)
            .filter(Payment.order_id == order_id)
            .order_by(Payment.id.desc())
            .first()
        )
        if not payment:
            return {"error": "Payment record not found"}

        payment.status = "completed"
        payment.transaction_id = session_id
        payment.payment_data = json.dumps({
            "provider": "stripe",
            "stripe_session_id": session_id,
            "stripe_payment_status": payment_status,
            "verified": True,
            "customer_email": session.get("customer_email"),
        })
        order.status = "paid"
        db.commit()

        base_url = str(request.base_url).rstrip("/")
        return {
            "success": True,
            "checkout_url": f"{base_url}/payment-success?order_id={order_id}",
        }
    except Exception as exc:
        db.rollback()
        return {"error": str(exc)}
    finally:
        db.close()
