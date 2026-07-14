from fastapi import APIRouter, Form
from fastapi.responses import RedirectResponse
import traceback

from backend.database import SessionLocal
from backend.models import User
import os
router = APIRouter(prefix="/auth", tags=["authentication"])


@router.post("/register")
def register(
    username: str = Form(...),
    email: str = Form(...),
    password: str = Form(...)
):
    db = SessionLocal()

    try:
        existing_user = db.query(User).filter(
            User.email == email
        ).first()

        if existing_user:
            return {"error": "Email already registered"}

        new_user = User(
            username=username,
            email=email,
            password=password
        )

        db.add(new_user)
        db.commit()
        db.refresh(new_user)

        print("REGISTER SUCCESS:", new_user.email)

        return RedirectResponse("/site", status_code=303)

    except Exception as e:
        db.rollback()
        traceback.print_exc()
        return {"error": str(e)}

    finally:
        db.close()


@router.post("/login")
def login(
    email: str = Form(...),
    password: str = Form(...)
):
    db = SessionLocal()

    try:
        print("Current Directory:", os.getcwd())
        print("Database URL:", db.bind.url)
        print("Database File:", os.path.abspath("smart_store.db"))

        users = db.query(User).all()
        print("Users in database:")
        for u in users:
            print(u.id, u.email, u.password)

        print("Email entered:", email)

        user = db.query(User).filter(User.email == email).first()

        print("User found:", user)

        if not user:
            return {"error": "Invalid credentials"}

        if user.password != password:
            return {"error": "Invalid credentials"}

        print("LOGIN SUCCESS")

        return RedirectResponse("/site", status_code=303)

    finally:
        db.close()