"""
Cart service module - manages shopping cart operations
"""
import threading
from backend.services.weight_sensor import check_theft_status

# In-memory session state
cart_items = []
_cart_lock = threading.RLock()


def get_cart_data():
    """
    Get current cart data including items, total, and security check.
    
    Returns:
        Dictionary with items, total amount, expected weight, and security status
    """
    with _cart_lock:
        items_snapshot = [item.copy() for item in cart_items]

    total = sum(item["price"] * item["qty"] for item in items_snapshot)
    expected_weight = sum(item["weight"] * item["qty"] for item in items_snapshot)

    return {
        "items": items_snapshot,
        "total": total,
        "expected_weight": expected_weight,
        "security": check_theft_status(expected_weight)
    }


def add_to_cart(product_obj):
    """
    Add product to cart or increment quantity if already present.
    
    Args:
        product_obj: Product database object
    """
    with _cart_lock:
        for item in cart_items:
            if item["name"] == product_obj.name:
                item["qty"] += 1
                return

        cart_items.append({
            "name": product_obj.name,
            "price": product_obj.price,
            "category": product_obj.category,
            "weight": product_obj.weight,
            "qty": 1
        })


def clear_cart():
    """Clear all items from cart."""
    global cart_items
    with _cart_lock:
        cart_items = []


def update_quantity(item_name, new_qty):
    """
    Update quantity of an item or remove if quantity <= 0.
    
    Args:
        item_name: Name of the item to update
        new_qty: New quantity value
    """
    global cart_items
    with _cart_lock:
        if new_qty <= 0:
            cart_items = [item for item in cart_items if item["name"] != item_name]
        else:
            for item in cart_items:
                if item["name"] == item_name:
                    item["qty"] = new_qty
                    break


def get_cart_count():
    """Get total number of items in cart."""
    with _cart_lock:
        return sum(item["qty"] for item in cart_items)


def get_cart_items():
    """Get copy of all cart items."""
    with _cart_lock:
        return [item.copy() for item in cart_items]
