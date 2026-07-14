import threading
import time

import cv2
import zxingcpp

from backend.services.cart import add_to_cart
from backend.database import SessionLocal
from backend.models import Product

LAST_SCAN = None
LAST_TIME = 0
LAST_PRODUCT = None

SCAN_DELAY = 1.2
FRAME_SKIP = 2
DOWNSCALE_FACTOR = 0.75

_scan_lock = threading.Lock()
_product_cache = {}


def pop_last_product():
    global LAST_PRODUCT

    with _scan_lock:
        product = LAST_PRODUCT
        LAST_PRODUCT = None

    return product


def _lookup_product(db, barcode):
    if barcode in _product_cache:
        return _product_cache[barcode]

    product = db.query(Product).filter(Product.barcode == barcode).first()

    if product is None:
        return None

    data = {
        "id": product.id,
        "name": product.name,
        "price": product.price,
        "category": product.category,
        "weight": product.weight,
    }

    _product_cache[barcode] = data
    return data


def generate_frames():
    global LAST_SCAN, LAST_TIME, LAST_PRODUCT

    cap = cv2.VideoCapture(0)

    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 960)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 540)

    db = SessionLocal()
    frame_index = 0

    try:
        while True:

            success, frame = cap.read()

            if not success:
                break

            frame_index += 1

            barcodes = []

            if frame_index % FRAME_SKIP == 0:

                work_frame = frame

                if DOWNSCALE_FACTOR < 1:
                    work_frame = cv2.resize(
                        frame,
                        None,
                        fx=DOWNSCALE_FACTOR,
                        fy=DOWNSCALE_FACTOR,
                        interpolation=cv2.INTER_LINEAR,
                    )

                barcodes = zxingcpp.read_barcodes(
                                work_frame,
                                try_harder=True
                            )

            now = time.time()

            for barcode in barcodes:

                barcode_data = barcode.text.strip()

                print("=" * 60)
                print("Barcode Detected :", barcode_data)

                with _scan_lock:
                    if (
                        barcode_data == LAST_SCAN
                        and now - LAST_TIME < SCAN_DELAY
                    ):
                        continue

                product_data = _lookup_product(db, barcode_data)

                print("Database Result :", product_data)

                if product_data is None:
                    print("Product Not Found")
                    continue

                product = db.get(Product, product_data["id"])

                if product is None:
                    continue

                if product.stock <= 0:
                    print("Out Of Stock")
                    continue

                add_to_cart(product)

                product.stock -= 1

                db.commit()

                with _scan_lock:
                    LAST_SCAN = barcode_data
                    LAST_TIME = now

                    LAST_PRODUCT = {
                        "id": product.id,
                        "name": product.name,
                        "price": product.price,
                        "category": product.category,
                    }

                print("Added To Cart :", product.name)

                try:
                    pts = barcode.position

                    if pts:

                        pts = [(int(p.x), int(p.y)) for p in pts]

                        for i in range(len(pts)):
                            cv2.line(
                                frame,
                                pts[i],
                                pts[(i + 1) % len(pts)],
                                (0, 255, 0),
                                2,
                            )

                        cv2.putText(
                            frame,
                            product.name,
                            pts[0],
                            cv2.FONT_HERSHEY_SIMPLEX,
                            0.6,
                            (0, 255, 0),
                            2,
                        )

                except Exception:
                    pass

            ret, buffer = cv2.imencode(".jpg", frame)

            if not ret:
                continue

            yield (
                b"--frame\r\n"
                b"Content-Type: image/jpeg\r\n\r\n"
                + buffer.tobytes()
                + b"\r\n"
            )

    finally:
        db.close()
        cap.release()