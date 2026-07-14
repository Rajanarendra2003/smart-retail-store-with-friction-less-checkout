import cv2
import threading
import time
import zxingcpp

from backend.database import SessionLocal
from backend.models import Product
from backend.services.cart import add_to_cart


LAST_PRODUCT = None
LAST_SCAN = None
LAST_TIME = 0

SCAN_DELAY = 2

_lock = threading.Lock()


def pop_last_product():
    global LAST_PRODUCT

    with _lock:
        product = LAST_PRODUCT
        LAST_PRODUCT = None
        return product


def generate_frames():

    global LAST_PRODUCT, LAST_SCAN, LAST_TIME

    cap = cv2.VideoCapture(0)

    cap.set(cv2.CAP_PROP_FRAME_WIDTH, 960)
    cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 540)

    print("Camera Open:", cap.isOpened())

    db = SessionLocal()

    try:

        while True:

            success, frame = cap.read()

            if not success:
                break


            # Detect QR / Barcode
            barcodes = zxingcpp.read_barcodes(frame)


            for barcode in barcodes:

                data = barcode.text.strip()

                print("Barcode Detected:", data)


                now = time.time()


                # Prevent duplicate scanning
                if data == LAST_SCAN and (now - LAST_TIME) < SCAN_DELAY:
                    continue


                # Find product
                product = db.query(Product).filter(
                    Product.barcode == data
                ).first()


                if product is None:
                    print("Product Not Found")
                    continue


                # Check stock
                if product.stock <= 0:
                    print("Out of Stock")
                    continue


                # Add cart
                add_to_cart(product)


                product.stock -= 1
                db.commit()


                with _lock:

                    LAST_SCAN = data
                    LAST_TIME = now

                    LAST_PRODUCT = {
                        "id": product.id,
                        "name": product.name,
                        "price": product.price,
                        "category": product.category
                    }


                print("Added To Cart:", product.name)



                # Draw barcode border
                try:

                    points = barcode.position

                    points = [
                        (int(p.x), int(p.y))
                        for p in points
                    ]


                    for i in range(len(points)):

                        cv2.line(
                            frame,
                            points[i],
                            points[(i + 1) % len(points)],
                            (0,255,0),
                            2
                        )


                    cv2.putText(
                        frame,
                        product.name,
                        points[0],
                        cv2.FONT_HERSHEY_SIMPLEX,
                        0.7,
                        (0,255,0),
                        2
                    )


                except Exception:
                    pass



            # Convert frame to jpg

            ret, buffer = cv2.imencode(
                ".jpg",
                frame
            )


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