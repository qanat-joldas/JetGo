
from fastapi import (
    APIRouter, Request, Depends,
    Form, HTTPException
)

from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from database import get_db
from models import User
from auth import decode_token

from dispatch import (
    lock_dispatch,
    dispatch_pending,
    ensure_availability
)


router = APIRouter()


def require_courier(request, db):

    token = request.cookies.get("jetgo_token")
    payload = decode_token(token) if token else None

    if not payload:
        raise HTTPException(401, "Жүйеге кіріңіз")

    user = db.query(User).filter(
        User.email == payload.get("sub")
    ).first()

    if not user or user.role != "courier":
        raise HTTPException(403, "Рұқсат жоқ")

    return user


@router.get("/api/courier/availability")
def get_availability(
    request: Request,
    db: Session = Depends(get_db)
):

    user = require_courier(request, db)

    ensure_availability(db)

    online = db.execute(
        text("""
            SELECT online
            FROM courier_availability
            WHERE courier_id = :id
        """),
        {"id": user.id}
    ).scalar_one_or_none()

    db.commit()

    return JSONResponse(
        {"online": bool(online)},
        headers={"Cache-Control": "no-store"}
    )


@router.post("/api/courier/availability")
def set_availability(
    request: Request,
    online: bool = Form(...),
    db: Session = Depends(get_db)
):

    origin = request.headers.get("origin")

    if origin != str(request.base_url).rstrip("/"):
        raise HTTPException(403, "Рұқсат жоқ")

    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403, "Рұқсат жоқ")

    user = require_courier(request, db)

    lock_dispatch(db)
    ensure_availability(db)

    db.execute(
        text("""
            INSERT INTO courier_availability
            (courier_id, online)
            VALUES (:id, :online)
            ON CONFLICT(courier_id)
            DO UPDATE SET online = excluded.online
        """),
        {
            "id": user.id,
            "online": int(online)
        }
    )

    assigned = 0

    if online:
        assigned = dispatch_pending(db)

    db.commit()

    return {
        "online": online,
        "assigned": assigned
    }
