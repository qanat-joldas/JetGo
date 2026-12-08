
from datetime import timezone, timedelta

from fastapi import APIRouter, Request, Depends, HTTPException
from fastapi.responses import JSONResponse
from sqlalchemy.orm import Session

from database import get_db
from models import User, Order, TrackingHistory
from auth import decode_token
from dispatch import lock_dispatch, dispatch_pending

router = APIRouter()

CANCELLED = "Бас тартылды"

CANCELLABLE = (
    "Қабылданды",
    "Курьер тағайындалды"
)


def require_user(request, db, roles):
    token = request.cookies.get("jetgo_token")
    payload = decode_token(token) if token else None

    if not payload:
        raise HTTPException(401, "Жүйеге кіріңіз")

    user = db.query(User).filter(
        User.email == payload.get("sub")
    ).first()

    if not user or user.role not in roles:
        raise HTTPException(403, "Рұқсат жоқ")

    return user


def check_origin(request):
    origin = request.headers.get("origin")

    if origin != str(request.base_url).rstrip("/"):
        raise HTTPException(403)

    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403)


def format_time(dt):
    if not dt:
        return ""

    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)

    return dt.astimezone(
        timezone(timedelta(hours=5))
    ).strftime("%d.%m.%Y %H:%M:%S")


@router.get("/api/order-tools")
def order_tools(
    request: Request,
    db: Session = Depends(get_db)
):
    user = require_user(
        request, db, ("client", "admin")
    )

    query = db.query(Order)

    if user.role == "client":
        query = query.filter(
            Order.client_id == user.id
        )

    orders = query.order_by(Order.id.desc()).all()

    result = {
        "role": user.role, "user_id": user.id,
        "cancelled": sum(
            o.status == CANCELLED for o in orders
        ),
        "orders": [],
        "notifications": []
    }

    for o in orders:

        can_cancel = (
            user.role == "client"
            and o.status in CANCELLABLE
            and o.payment_status == "Төленбеген"
        )

        can_pay = (
            user.role == "admin"
            and o.status == "Жеткізілді"
            and o.payment_status == "Төленбеген"
        )

        if can_cancel or can_pay:
            result["orders"].append({
                "id": o.id,
                "number": o.tracking_number,
                "status": o.status,
                "price": float(o.price),
                "payment_method": o.payment_method,
                "can_cancel": can_cancel,
                "can_pay": can_pay
            })

    if user.role == "client":

        rows = db.query(
            TrackingHistory, Order
        ).join(
            Order,
            TrackingHistory.order_id == Order.id
        ).filter(
            Order.client_id == user.id,
            TrackingHistory.status != "GPS"
        ).order_by(
            TrackingHistory.id.desc()
        ).limit(15).all()

        for event, order in rows:

            result["notifications"].append({
                "id": event.id,
                "number": order.tracking_number,
                "status": event.status,
                "time": format_time(event.created_at)
            })

    return JSONResponse(
        result,
        headers={"Cache-Control": "no-store"}
    )


@router.post("/api/orders/{order_id}/cancel")
def cancel_order(
    order_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    check_origin(request)

    user = require_user(
        request, db, ("client",)
    )

    lock_dispatch(db)

    order = db.query(Order).filter(
        Order.id == order_id,
        Order.client_id == user.id
    ).first()

    if not order:
        raise HTTPException(404)

    if order.status not in CANCELLABLE:
        raise HTTPException(
            409,
            "Бұл тапсырыстан бас тартуға болмайды"
        )

    if order.payment_status != "Төленбеген":
        raise HTTPException(
            409,
            "Төленген тапсырысты әкімші арқылы тоқтатыңыз"
        )

    order.status = CANCELLED
    order.courier_id = None
    order.latitude = None
    order.longitude = None

    db.query(TrackingHistory).filter(
        TrackingHistory.order_id == order.id,
        TrackingHistory.status == "GPS"
    ).delete()

    db.add(TrackingHistory(
        order_id=order.id,
        status=CANCELLED,
        location="Клиент тапсырыстан бас тартты"
    ))

    dispatch_pending(db)

    db.commit()

    return {"ok": True}


@router.post("/api/orders/{order_id}/paid")
def mark_paid(
    order_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    check_origin(request)

    require_user(
        request, db, ("admin",)
    )

    lock_dispatch(db)

    order = db.get(Order, order_id)

    if not order:
        raise HTTPException(404)

    if order.status != "Жеткізілді":
        raise HTTPException(
            409,
            "Жеткізілім аяқталмаған"
        )

    if order.payment_status == "Төленген":
        return {"ok": True}

    if order.payment_status != "Төленбеген":
        raise HTTPException(409)

    order.payment_status = "Төленген"

    db.commit()

    return {"ok": True}
