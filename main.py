import secrets
from datetime import datetime, timezone, timedelta
from urllib.parse import quote
import math
from fastapi import FastAPI, Depends, HTTPException, Request, Form
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from fastapi.responses import RedirectResponse, JSONResponse
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from pydantic import ValidationError
from database import engine, Base, get_db, SessionLocal, BASE_DIR
from models import User, Service, Order, TrackingHistory
from schemas import UserCreate, UserResponse, Token
from auth import hash_password, verify_password, create_access_token, decode_token
from dispatch import lock_dispatch, dispatch_pending

Base.metadata.create_all(bind=engine)
app = FastAPI(title="JetGo", description="Курьерлік жеткізілімдерді бақылау жүйесі", version="1.0.0")
app.mount("/static", StaticFiles(directory=BASE_DIR / "static"), name="static")
templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")


def init_services():
    with SessionLocal() as db:
        lock_dispatch(db)
        if db.query(Service).count() == 0:
            db.add_all([
                Service(name="Сәлемдеме", description="Күнделікті сәлемдемелерді жеткізу", price=1500, icon="package"),
                Service(name="Құжаттар", description="Маңызды құжаттарды жеткізу", price=1000, icon="file-text"),
                Service(name="Экспресс", description="Жедел курьерлік жеткізілім", price=2500, icon="bike"),
                Service(name="Жүк тасымалдау", description="Ірі көлемді жүктерді жеткізу", price=5000, icon="truck"),
            ])
        dispatch_pending(db)
        db.commit()


init_services()


def find_user(token, db):
    if not token:
        return None
    payload = decode_token(token)
    if not payload or not payload.get("sub"):
        return None
    return db.query(User).filter(User.email == payload["sub"]).first()


def browser_user(request, db):
    return find_user(request.cookies.get("jetgo_token"), db)


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)):
    user = find_user(token, db)
    if not user:
        raise HTTPException(401, "Авторизация қажет")
    return user


def check_origin(request):
    origin = request.headers.get("origin")
    if origin and origin != str(request.base_url).rstrip("/"):
        raise HTTPException(403)
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403)


def role_home(user):
    return {"admin": "/admin", "courier": "/courier"}.get(user.role, "/client")


def create_user(data, db):
    email = data.email.strip().lower()
    if db.query(User).filter(User.email == email).first():
        raise HTTPException(400, "Бұл электрондық пошта тіркелген")
    user = User(name=data.name.strip(), email=email, phone=data.phone.strip(),
                password_hash=hash_password(data.password), role="client")
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(400, "Бұл электрондық пошта тіркелген")
    db.refresh(user)
    return user


def add_history(db, order, status, location):
    db.add(TrackingHistory(order_id=order.id, status=status, location=location))


@app.get("/")
def home(request: Request, tracking: str = "", db: Session = Depends(get_db)):
    services = db.query(Service).order_by(Service.id).all()
    user = browser_user(request, db)
    tracking = tracking.strip().upper()
    if tracking:
        return RedirectResponse("/tracking/" + quote(tracking, safe=""), status_code=303)
    order = None
    return templates.TemplateResponse(request=request, name="index.html", context={
        "services": services, "tracking": tracking, "order": order, "user": user})


@app.get("/login")
def login_page(request: Request, registered: int = 0):
    return templates.TemplateResponse(request=request, name="login.html", context={"error": "", "registered": registered})


@app.post("/login")
def browser_login(request: Request, email: str = Form(...), password: str = Form(...), db: Session = Depends(get_db)):
    check_origin(request)
    user = db.query(User).filter(User.email == email.strip().lower()).first()
    if not user or not verify_password(password, user.password_hash):
        return templates.TemplateResponse(request=request, name="login.html", context={
            "error": "Email немесе құпиясөз қате", "registered": 0}, status_code=401)
    response = RedirectResponse(role_home(user) if user.role != "client" else "/", status_code=303)
    response.set_cookie("jetgo_token", create_access_token({"sub": user.email}), httponly=True,
                        secure=request.url.scheme == "https", samesite="lax", max_age=86400)
    return response


@app.get("/register")
def register_page(request: Request):
    return templates.TemplateResponse(request=request, name="register.html", context={"error": ""})


@app.post("/signup")
def browser_register(request: Request, name: str = Form(...), email: str = Form(...), phone: str = Form(...),
                     password: str = Form(...), confirm_password: str = Form(...), db: Session = Depends(get_db)):
    check_origin(request)
    if password != confirm_password:
        error = "Құпиясөздер сәйкес келмейді"
    else:
        try:
            data = UserCreate(name=name.strip(), email=email.strip(), phone=phone.strip(), password=password)
            create_user(data, db)
            return RedirectResponse("/login?registered=1", status_code=303)
        except ValidationError:
            error = "Мәліметтерді дұрыс толтырыңыз"
        except HTTPException as exc:
            error = exc.detail
    return templates.TemplateResponse(request=request, name="register.html", context={"error": error}, status_code=400)


@app.post("/logout")
def logout(request: Request):
    check_origin(request)
    response = RedirectResponse("/", status_code=303)
    response.delete_cookie("jetgo_token")
    return response


@app.get("/client")
def client_page(request: Request, service_id: int = 0, created: int = 0, db: Session = Depends(get_db)):
    user = browser_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    if user.role != "client":
        return RedirectResponse(role_home(user), status_code=303)
    services = db.query(Service).order_by(Service.id).all()
    orders = db.query(Order).filter(Order.client_id == user.id).order_by(Order.id.desc()).all()
    return templates.TemplateResponse(request=request, name="client.html", context={
        "user": user, "services": services, "orders": orders, "selected_service": service_id, "created": created})


@app.post("/create-order")
def create_order(request: Request, service_id: int = Form(...), sender_name: str = Form(...),
                 receiver_name: str = Form(...), receiver_phone: str = Form(...), from_address: str = Form(...),
                 to_address: str = Form(...), description: str = Form(""), payment_method: str = Form(...),
                 db: Session = Depends(get_db)):
    check_origin(request)
    user = browser_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    if user.role != "client":
        raise HTTPException(403)
    fields = [(sender_name, 100), (receiver_name, 100), (receiver_phone, 20), (from_address, 250), (to_address, 250)]
    if any(not v.strip() or len(v) > limit for v, limit in fields) or len(description) > 1000:
        raise HTTPException(400, "Міндетті өрістерді дұрыс толтырыңыз")
    if payment_method not in ["Қолма-қол", "Картамен"]:
        raise HTTPException(400, "Төлем әдісі дұрыс емес")
    lock_dispatch(db)
    service = db.get(Service, service_id)
    if not service:
        raise HTTPException(404, "Қызмет табылмады")
    order = Order(tracking_number="JG" + secrets.token_hex(8).upper(), client_id=user.id,
                  service_id=service.id, sender_name=sender_name.strip(), receiver_name=receiver_name.strip(),
                  receiver_phone=receiver_phone.strip(), from_address=from_address.strip(), to_address=to_address.strip(),
                  description=description.strip(), price=service.price, payment_method=payment_method,
                  payment_status="Төленбеген", status="Қабылданды")
    try:
        db.add(order)
        db.flush()
        add_history(db, order, "Қабылданды", from_address.strip())
        dispatch_pending(db)
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Тапсырысты қайта рәсімдеңіз")
    return RedirectResponse("/client?created=1#orders", status_code=303)


@app.get("/admin")
def admin_page(request: Request, db: Session = Depends(get_db)):
    user = browser_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    if user.role != "admin":
        raise HTTPException(403, "Тек әкімшіге рұқсат берілген")
    orders = db.query(Order).order_by(Order.id.desc()).all()
    completed = sum(o.status == "Жеткізілді" for o in orders)
    waiting = sum(o.status == "Қабылданды" and o.courier_id is None for o in orders)
    return templates.TemplateResponse(request=request, name="admin.html", context={
        "user": user, "orders": orders, "total": len(orders), "completed": completed,
        "active": sum(o.status in ("Курьер тағайындалды", "Курьерге берілді", "Жолда") for o in orders), "waiting": waiting})


TRANSITIONS = {"Курьер тағайындалды": "Курьерге берілді", "Курьерге берілді": "Жолда", "Жолда": "Жеткізілді"}


@app.get("/courier")
def courier_page(request: Request, db: Session = Depends(get_db)):
    user = browser_user(request, db)
    if not user:
        return RedirectResponse("/login", status_code=303)
    if user.role != "courier":
        raise HTTPException(403, "Тек курьерге рұқсат берілген")
    orders = db.query(Order).filter(Order.courier_id == user.id).order_by(Order.id.desc()).all()
    return templates.TemplateResponse(request=request, name="courier.html", context={
        "user": user, "orders": orders, "next_status": TRANSITIONS})


def status_location(fix, new_status, pickup_address):
    if fix and fix.created_at and fix.latitude is not None and fix.longitude is not None:
        stamp = fix.created_at
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - stamp).total_seconds()
        if (0 <= age <= 120 and math.isfinite(fix.latitude) and
                math.isfinite(fix.longitude) and -90 <= fix.latitude <= 90 and
                -180 <= fix.longitude <= 180):
            return f"GPS: {fix.latitude:.4f}, {fix.longitude:.4f}"
    if new_status == "Курьерге берілді" and pickup_address:
        return "Алып кету мекенжайы (тапсырыста): " + pickup_address
    return "Жаңа GPS дерегі жоқ"


@app.post("/courier/status/{order_id}")
def update_status(order_id: int, request: Request,
                  expected_status: str = Form(...), db: Session = Depends(get_db)):
    check_origin(request)
    user = browser_user(request, db)
    if not user or user.role != "courier":
        raise HTTPException(403)
    lock_dispatch(db)
    order = db.query(Order).filter(Order.id == order_id, Order.courier_id == user.id).first()
    if not order:
        raise HTTPException(404)
    if order.status != expected_status:
        return RedirectResponse("/courier", status_code=303)
    new_status = TRANSITIONS.get(order.status)
    if not new_status:
        raise HTTPException(400, "Мәртебені өзгерту мүмкін емес")
    # Use the last server-confirmed GPS fix, not a manually entered address.
    fix = db.query(TrackingHistory).filter(
        TrackingHistory.order_id == order.id,
        TrackingHistory.status == "GPS"
    ).first()
    location = status_location(fix, new_status, order.from_address)
    order.status = new_status
    if new_status == "Жеткізілді":
        order.latitude = None
        order.longitude = None
        db.query(TrackingHistory).filter(TrackingHistory.order_id == order.id, TrackingHistory.status == "GPS").delete()
    add_history(db, order, new_status, location)
    if new_status == "Жеткізілді":
        dispatch_pending(db)
    db.commit()
    return RedirectResponse("/courier", status_code=303)


@app.get("/services")
def get_services(db: Session = Depends(get_db)):
    return db.query(Service).all()


@app.post("/register", response_model=UserResponse)
def register(data: UserCreate, db: Session = Depends(get_db)):
    return create_user(data, db)


@app.post("/token", response_model=Token)
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == form.username.strip().lower()).first()
    if not user or not verify_password(form.password, user.password_hash):
        raise HTTPException(401, "Email немесе құпиясөз қате")
    return {"access_token": create_access_token({"sub": user.email}), "token_type": "bearer"}


@app.get("/me", response_model=UserResponse)
def profile(user: User = Depends(get_current_user)):
    return user


# GPS coordinates are accepted only from the assigned courier while delivering.
@app.post("/courier/gps/{order_id}")
def courier_gps(order_id: int, request: Request,
                latitude: float = Form(...), longitude: float = Form(...),
                db: Session = Depends(get_db)):
    check_origin(request)
    user = browser_user(request, db)
    if not user or user.role != "courier":
        raise HTTPException(403)
    if not (math.isfinite(latitude) and math.isfinite(longitude) and
            -90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise HTTPException(400, "Координаттар дұрыс емес")
    lock_dispatch(db)
    order = db.query(Order).filter(Order.id == order_id, Order.courier_id == user.id).first()
    if not order:
        raise HTTPException(404)
    if order.status not in ("Курьерге берілді", "Жолда"):
        raise HTTPException(409, "Жеткізілім белсенді емес")
    order.latitude = latitude
    order.longitude = longitude
    fix = db.query(TrackingHistory).filter(TrackingHistory.order_id == order.id,
                                           TrackingHistory.status == "GPS").first()
    if not fix:
        fix = TrackingHistory(order_id=order.id, status="GPS", location="GPS")
        db.add(fix)
    fix.latitude, fix.longitude = latitude, longitude
    fix.created_at = datetime.now(timezone.utc)
    db.commit()
    return {"ok": True}


def local_time(dt):
    if not dt:
        return ""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone(timedelta(hours=5))).strftime("%d.%m.%Y %H:%M:%S")


def tracking_data(tracking_number, request, db):
    order = db.query(Order).filter(Order.tracking_number == tracking_number.strip().upper()).first()
    if not order:
        return None
    user = browser_user(request, db)
    private = bool(user and (user.role == "admin" or
                    (user.role == "client" and order.client_id == user.id) or
                    (user.role == "courier" and order.courier_id == user.id)))
    rows = db.query(TrackingHistory).filter(TrackingHistory.order_id == order.id,
                    TrackingHistory.status != "GPS").order_by(TrackingHistory.id).all()
    result = {"tracking_number": order.tracking_number, "status": order.status,
              "private": private, "history": [
                  {"status": r.status, "time": local_time(r.created_at),
                   "location": (r.location if private else None)} for r in rows],
              "gps": None}
    if private:
        result["from_address"] = order.from_address
        result["to_address"] = order.to_address

    if private and order.status in ("Курьерге берілді", "Жолда"):
        fix = db.query(TrackingHistory).filter(TrackingHistory.order_id == order.id,
                    TrackingHistory.status == "GPS").first()
        if fix and fix.latitude is not None and fix.longitude is not None:
            stamp = fix.created_at
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=timezone.utc)
            age = max(0, int((datetime.now(timezone.utc) - stamp).total_seconds()))
            result["gps"] = {"latitude": fix.latitude, "longitude": fix.longitude,
                             "time": local_time(stamp), "age_seconds": age}
    return result


@app.get("/tracking/{tracking_number}")
def tracking_page(tracking_number: str, request: Request, db: Session = Depends(get_db)):
    data = tracking_data(tracking_number, request, db)
    return templates.TemplateResponse(request=request, name="tracking.html",
        context={"data": data, "tracking_number": tracking_number, "user": browser_user(request, db)},
        status_code=200 if data else 404,
        headers={"Cache-Control": "no-store", "Referrer-Policy": "strict-origin"})


@app.get("/api/tracking/{tracking_number}")
def tracking_api(tracking_number: str, request: Request, db: Session = Depends(get_db)):
    data = tracking_data(tracking_number, request, db)
    if not data:
        raise HTTPException(404, "Сәлемдеме табылмады")
    return JSONResponse(data, headers={"Cache-Control": "no-store"})
from management import router as management_router
app.include_router(management_router)
from courier_mode import router as courier_mode_router
app.include_router(courier_mode_router)
from order_tools import router as order_tools_router
app.include_router(order_tools_router)

from jetgo_extra import router as jetgo_extra_router, local as jetgo_local_time
app.include_router(jetgo_extra_router)
templates.env.filters["jetgo_local"] = jetgo_local_time
