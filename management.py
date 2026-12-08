from sqlalchemy import text

from pathlib import Path

from fastapi import APIRouter, Request, Depends, Form, HTTPException
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from database import get_db
from models import User, Service, Order
from auth import decode_token, hash_password
from dispatch import lock_dispatch, dispatch_pending


router = APIRouter()

BASE_DIR = Path(__file__).resolve().parent

templates = Jinja2Templates(
    directory=str(BASE_DIR / "templates")
)


def require_admin(request, db):
    token = request.cookies.get("jetgo_token")

    payload = decode_token(token) if token else None

    if not payload:
        raise HTTPException(401, "Жүйеге кіріңіз")

    user = db.query(User).filter(
        User.email == payload.get("sub")
    ).first()

    if not user or user.role != "admin":
        raise HTTPException(403, "Тек әкімшіге рұқсат")

    return user


def check_origin(request):
    origin = request.headers.get("origin")

    if origin and origin != str(request.base_url).rstrip("/"):
        raise HTTPException(403)

    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403)


@router.get("/admin/management")
def management(
    request: Request,
    db: Session = Depends(get_db)
):
    user = require_admin(request, db)

    services = db.query(Service).order_by(Service.id).all()
    users = db.query(User).order_by(User.id).all()
    online_ids = set(db.execute(text(
        "SELECT courier_id FROM courier_availability WHERE online = 1"
    )).scalars().all())
    orders = db.query(Order).all()

    delivered = [
        o for o in orders
        if o.status == "Жеткізілді"
    ]

    delivered_total = sum(
        o.price or 0 for o in delivered
    )

    paid_total = sum(
        o.price or 0 for o in delivered
        if o.payment_status == "Төленген"
    )

    unpaid_total = delivered_total - paid_total

    return templates.TemplateResponse(
        request=request,
        name="management.html",
        context={
            "user": user,
            "services": services,
            "users": users, "online_ids": online_ids,
            "delivered_total": delivered_total,
            "paid_total": paid_total,
            "unpaid_total": unpaid_total,
            "clients": sum(
                u.role == "client" for u in users
            ),
            "couriers": sum(
                u.role == "courier" for u in users
            )
        }
    )


# Жаңа қызмет қосу

@router.post("/admin/service/add")
def add_service(
    request: Request,
    name: str = Form(...),
    description: str = Form(...),
    price: int = Form(..., ge=1, le=10000000),
    icon: str = Form("package"),
    db: Session = Depends(get_db)
):
    check_origin(request)
    require_admin(request, db)

    if not name.strip() or len(name) > 100:
        raise HTTPException(400, "Қызмет атауы дұрыс емес")

    if len(description) > 500:
        raise HTTPException(400, "Сипаттама тым ұзын")

    if icon not in ["package", "file-text", "bike", "truck"]:
        raise HTTPException(400, "Белгіше дұрыс емес")

    service = Service(
        name=name.strip(),
        description=description.strip(),
        price=price,
        icon=icon
    )

    db.add(service)
    db.commit()

    return RedirectResponse(
        "/admin/management#services",
        status_code=303
    )


# Қызметті өзгерту

@router.post("/admin/service/edit/{service_id}")
def edit_service(
    service_id: int,
    request: Request,
    name: str = Form(...),
    description: str = Form(...),
    price: int = Form(..., ge=1, le=10000000),
    db: Session = Depends(get_db)
):
    check_origin(request)
    require_admin(request, db)

    service = db.get(Service, service_id)

    if not service:
        raise HTTPException(404, "Қызмет табылмады")

    if not name.strip() or len(name) > 100:
        raise HTTPException(400, "Атауы дұрыс емес")

    if len(description) > 500:
        raise HTTPException(400, "Сипаттама тым ұзын")

    service.name = name.strip()
    service.description = description.strip()
    service.price = price

    db.commit()

    return RedirectResponse(
        "/admin/management#services",
        status_code=303
    )


# Қызметті жою

@router.post("/admin/service/delete/{service_id}")
def delete_service(
    service_id: int,
    request: Request,
    db: Session = Depends(get_db)
):
    check_origin(request)
    require_admin(request, db)

    lock_dispatch(db)

    service = db.get(Service, service_id)

    if not service:
        raise HTTPException(404, "Қызмет табылмады")

    used = db.query(Order).filter(
        Order.service_id == service_id
    ).first()

    if used:
        raise HTTPException(
            409,
            "Бұл қызметке байланысты тапсырыстар бар. "
            "Қызметті жоюға болмайды."
        )

    if db.query(Service).count() <= 1:
        raise HTTPException(
            400,
            "Кемінде бір қызмет қалуы керек"
        )

    db.delete(service)
    db.commit()

    return RedirectResponse(
        "/admin/management#services",
        status_code=303
    )


# Жаңа курьер тіркеу

@router.post("/admin/courier/add")
def add_courier(
    request: Request,
    name: str = Form(...),
    email: str = Form(...),
    phone: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db)
):
    check_origin(request)
    require_admin(request, db)

    name = name.strip()
    email = email.strip().lower()
    phone = phone.strip()

    if not 2 <= len(name) <= 100:
        raise HTTPException(400, "Аты дұрыс емес")

    if not 7 <= len(phone) <= 20:
        raise HTTPException(400, "Телефон дұрыс емес")

    if "@" not in email or len(email) > 254:
        raise HTTPException(400, "Email дұрыс емес")

    if not 8 <= len(password) <= 128:
        raise HTTPException(
            400,
            "Құпиясөз кемінде 8 таңба болуы керек"
        )

    lock_dispatch(db)

    existing = db.query(User).filter(
        User.email == email
    ).first()

    if existing:
        raise HTTPException(
            400,
            "Бұл Email бұрын тіркелген"
        )

    courier = User(
        name=name,
        email=email,
        phone=phone,
        password_hash=hash_password(password),
        role="courier"
    )

    try:
        db.add(courier)
        db.flush()

        dispatch_pending(db)

        db.commit()

    except IntegrityError:
        db.rollback()
        raise HTTPException(
            409,
            "Email бұрын тіркелген"
        )

    return RedirectResponse(
        "/admin/management#users",
        status_code=303
    )
