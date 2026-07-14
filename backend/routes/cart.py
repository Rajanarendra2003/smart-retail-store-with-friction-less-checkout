"""
Cart routes - Manage shopping cart operations
"""
from fastapi import APIRouter, Form
from backend.services.cart import (
    get_cart_data,
    add_to_cart,
    clear_cart,
    update_quantity,
    get_cart_count,
)
from backend.database import SessionLocal
from backend.models import Product

router = APIRouter(prefix="/api/cart", tags=["cart"])


@router.get("")
@router.get("/")
def get_cart():
    """Get current cart contents and totals."""
    return get_cart_data()


@router.get("/count")
def cart_count():
    """Get total number of items in cart."""
    return {"count": get_cart_count()}


@router.post("/add")
def add_item(product_id: int = Form(...)):
    """Add product to cart by ID."""
    db = SessionLocal()
    try:
        product = db.query(Product).filter(Product.id == product_id).first()
        if not product:
            return {"error": "Product not found"}
        
        add_to_cart(product)
        return {"success": True, "product": product.name}
    finally:
        db.close()


@router.post("/update")
def update_item(item_name: str = Form(...), quantity: int = Form(...)):
    """Update quantity of cart item."""
    if quantity < 0:
        return {"error": "Quantity cannot be negative"}
    
    update_quantity(item_name, quantity)
    return {"success": True, "quantity": quantity}


@router.post("/clear")
def clear():
    """Clear all items from cart."""
    clear_cart()
    return {"success": True, "message": "Cart cleared"}
