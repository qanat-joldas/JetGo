import json
import math
import os
import re
import time
from threading import Lock
from datetime import datetime, timezone, timedelta
from urllib.parse import urlencode
from urllib.request import Request as URLRequest, urlopen

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import Table, Column, Integer, String, Text, ForeignKey, select, func, text
from sqlalchemy.orm import Session
from database import Base, engine, get_db
from models import User, Order, TrackingHistory
from auth import decode_token
from dispatch import lock_dispatch, ensure_availability

router = APIRouter(prefix='/api/jetgo')
ACTIVE = ('Курьер тағайындалды', 'Курьерге берілді', 'Жолда')
DONE = 'Жеткізілді'
CANCELLED = 'Бас тартылды'
PAID = 'Төленген'
UNPAID = 'Төленбеген'
LOCAL = timezone(timedelta(hours=5))

messages = Table('jetgo_chat_messages', Base.metadata,
    Column('id', Integer, primary_key=True),
    Column('order_id', Integer, ForeignKey(Order.__table__.c.id), nullable=False, index=True),
    Column('sender_id', Integer, ForeignKey(User.__table__.c.id), nullable=False),
    Column('body', Text, nullable=False),
    Column('sent_at', String(40), nullable=False))
ratings = Table('jetgo_order_ratings', Base.metadata,
    Column('order_id', Integer, ForeignKey(Order.__table__.c.id), primary_key=True),
    Column('courier_id', Integer, ForeignKey(User.__table__.c.id), nullable=False, index=True),
    Column('stars', Integer, nullable=False),
    Column('created_at', String(40), nullable=False))
messages.create(bind=engine, checkfirst=True)
ratings.create(bind=engine, checkfirst=True)


def user_for(request, db, roles):
    token = request.cookies.get('jetgo_token')
    payload = decode_token(token) if token else None
    if not payload:
        raise HTTPException(401, 'Жүйеге кіріңіз')
    user = db.query(User).filter(User.email == payload.get('sub')).first()
    if not user or user.role not in roles:
        raise HTTPException(403, 'Рұқсат жоқ')
    return user


def same_origin(request):
    if request.headers.get('origin') != str(request.base_url).rstrip('/') or request.headers.get('sec-fetch-site') == 'cross-site':
        raise HTTPException(403, 'Рұқсат жоқ')


def owned(db, user, order_id):
    field = Order.client_id if user.role == 'client' else Order.courier_id
    order = db.query(Order).filter(Order.id == order_id, field == user.id).first()
    if not order:
        raise HTTPException(404, 'Тапсырыс табылмады')
    return order


def local(dt):
    if not dt:
        return ''
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(LOCAL).strftime('%d.%m.%Y %H:%M:%S')


def now():
    return datetime.now(LOCAL).isoformat(timespec='seconds')


def no_cache(data):
    return JSONResponse(data, headers={'Cache-Control': 'no-store'})


@router.get('/overview')
def overview(request: Request, db: Session = Depends(get_db)):
    user = user_for(request, db, ('client', 'courier', 'admin'))
    query = db.query(Order)
    if user.role == 'client':
        query = query.filter(Order.client_id == user.id)
    elif user.role == 'courier':
        query = query.filter(Order.courier_id == user.id)
    result = {'role': user.role, 'user_id': user.id, 'orders': [], 'events': [],
              'cancelled': query.filter(Order.status == CANCELLED).count()}
    relevant = query.filter(Order.status != CANCELLED)
    # Keep actionable orders visible even if older than the history window.
    recent = relevant.order_by(Order.id.desc()).limit(100).all()
    action_filter = Order.status.in_(ACTIVE + ('Қабылданды',)) if user.role != 'admin' else ((Order.status == DONE) & (Order.payment_status == UNPAID))
    by_id = {o.id: o for o in recent}
    for o in relevant.filter(action_filter).all():
        by_id[o.id] = o
    orders = sorted(by_id.values(), key=lambda o: o.id, reverse=True)
    rating_map = dict(db.execute(select(ratings.c.order_id, ratings.c.stars).where(ratings.c.order_id.in_(list(by_id)))).all()) if by_id else {}
    for o in orders:
        result['orders'].append({'id': o.id, 'number': o.tracking_number, 'status': o.status,
            'price': float(o.price or 0), 'payment': o.payment_status,
            'can_cancel': user.role == 'client' and o.status in ('Қабылданды', ACTIVE[0]) and o.payment_status == UNPAID,
            'can_pay': user.role == 'admin' and o.status == DONE and o.payment_status == UNPAID,
            'chat': user.role in ('client','courier') and o.courier_id is not None and o.status in ACTIVE + (DONE,),
            'chat_write': o.status in ACTIVE,
            'rate': user.role == 'client' and o.status == DONE and o.courier_id is not None and o.id not in rating_map,
            'stars': rating_map.get(o.id)})
    if user.role != 'admin':
        events = db.query(TrackingHistory, Order).join(Order, TrackingHistory.order_id == Order.id)
        if user.role == 'client':
            events = events.filter(Order.client_id == user.id, TrackingHistory.status != 'GPS')
        else:
            events = events.filter(Order.courier_id == user.id, TrackingHistory.status == ACTIVE[0])
        result['events'] = [{'id': e.id, 'number': o.tracking_number, 'status': e.status, 'time': local(e.created_at)}
            for e, o in events.order_by(TrackingHistory.id.desc()).limit(50).all()]
    if user.role == 'courier':
        completed = query.filter(Order.status == DONE)
        gross = float(completed.with_entities(func.sum(Order.price)).scalar() or 0)
        paid = float(completed.filter(Order.payment_status == PAID).with_entities(func.sum(Order.price)).scalar() or 0)
        try:
            share = float(os.getenv('JETGO_COURIER_SHARE', '0.70'))
            if not math.isfinite(share) or not 0 <= share <= 1:
                share = 0.70
        except ValueError:
            share = 0.70
        avg, count = db.execute(select(func.avg(ratings.c.stars), func.count()).select_from(ratings).where(ratings.c.courier_id == user.id)).one()
        result['stats'] = {'completed': completed.count(), 'gross': gross, 'paid': paid,
            'share': round(share*100, 2), 'earnings': round(paid*share, 2), 'rating': round(float(avg), 2) if avg is not None else None, 'rated': count}
    if user.role == 'admin':
        ensure_availability(db)
        online = set(db.execute(text('SELECT courier_id FROM courier_availability WHERE online = 1')).scalars().all())
        result['couriers'] = [{'name': c.name, 'online': c.id in online} for c in db.query(User).filter(User.role == 'courier').order_by(User.id).all()]
    return no_cache(result)


@router.get('/chat/{order_id}')
def get_chat(order_id: int, request: Request, db: Session = Depends(get_db)):
    user = user_for(request, db, ('client','courier'))
    order = owned(db, user, order_id)
    if order.courier_id is None or order.status not in ACTIVE + (DONE,):
        raise HTTPException(409, 'Чат қолжетімсіз')
    rows = db.execute(select(messages).where(messages.c.order_id == order.id).order_by(messages.c.id.desc()).limit(100)).mappings().all()
    return no_cache({'write': order.status in ACTIVE, 'messages': [
        {'id': m['id'], 'mine': m['sender_id'] == user.id, 'body': m['body'],
         'time': local(datetime.fromisoformat(m['sent_at']))} for m in reversed(rows)]})


@router.post('/chat/{order_id}')
def post_chat(order_id: int, request: Request, body: str = Form(..., min_length=1, max_length=1000), db: Session = Depends(get_db)):
    same_origin(request)
    user = user_for(request, db, ('client','courier'))
    lock_dispatch(db)
    order = owned(db, user, order_id)
    if order.courier_id is None or order.status not in ACTIVE:
        raise HTTPException(409, 'Чат жабық')
    body = body.strip()
    if not body:
        raise HTTPException(400, 'Хабарлама бос')
    db.execute(messages.insert().values(order_id=order.id, sender_id=user.id, body=body, sent_at=now()))
    db.commit()
    return {'ok': True}


@router.post('/rating/{order_id}')
def rate(order_id: int, request: Request, stars: int = Form(..., ge=1, le=5), db: Session = Depends(get_db)):
    same_origin(request)
    user = user_for(request, db, ('client',))
    lock_dispatch(db)
    order = owned(db, user, order_id)
    if order.status != DONE or order.courier_id is None:
        raise HTTPException(409, 'Жеткізілім аяқталмаған')
    if db.execute(select(ratings.c.order_id).where(ratings.c.order_id == order.id)).first():
        raise HTTPException(409, 'Баға бұрын қойылған')
    db.execute(ratings.insert().values(order_id=order.id, courier_id=order.courier_id, stars=stars, created_at=now()))
    db.commit()
    return {'ok': True}


geo_lock = Lock()
last_lookup = 0.0

@router.post('/geocode')
def geocode(request: Request, q: str = Form(..., min_length=3, max_length=250), demo: bool = Form(False), db: Session = Depends(get_db)):
    same_origin(request)
    user_for(request, db, ('client','courier','admin'))
    if not demo:
        raise HTTPException(400, 'Тек тестілік мекенжаймен қолданыңыз')
    global last_lookup
    if not geo_lock.acquire(blocking=False):
        raise HTTPException(429, 'Іздеу жүріп жатыр, кейін қайталаңыз')
    try:
        if time.monotonic() - last_lookup < 2:
            raise HTTPException(429, 'Бірнеше секундтан кейін қайталаңыз')
        normalized = ' '.join(q.split())
        variant = re.sub(r'Көкшетау', 'Кокшетау', normalized, flags=re.I)
        variant = re.sub(r'Абылай хан(а)?', 'Абылай хана', variant, flags=re.I)
        if ',' not in variant and not re.search(r'к[оө]кшетау|кокчетав', variant, re.I):
            variant = 'Кокшетау, ' + variant
        queries = list(dict.fromkeys([normalized, variant]))
        for i, term in enumerate(queries):
            if i:
                time.sleep(1.1)
            last_lookup = time.monotonic()
            params = urlencode({'q': term, 'countrycode':'KZ', 'limit':5, 'lang':'ru'})
            req = URLRequest('https://photon.komoot.io/api/?' + params, headers={'User-Agent':'JetGo-Student-Demo/1.0','Accept':'application/json'})
            try:
                with urlopen(req, timeout=7) as response:
                    data = json.loads(response.read(512000))
            except Exception:
                raise HTTPException(503, 'Мекенжай сервисі қолжетімсіз')
            features = []
            for f in data.get('features', [])[:5]:
                p = f.get('properties') or {}
                c = (f.get('geometry') or {}).get('coordinates') or []
                if len(c) != 2 or not all(isinstance(x, (int,float)) and math.isfinite(x) for x in c) or not (-180 <= c[0] <= 180 and -90 <= c[1] <= 90):
                    continue
                if str(p.get('countrycode', '')).upper() != 'KZ':
                    continue
                features.append({'geometry':{'coordinates':c}, 'properties':{k:str(p[k]) for k in ('city','street','housenumber','name','country','state') if p.get(k)}})
            if features:
                return no_cache({'features':features})
        return no_cache({'features':[]})
    finally:
        geo_lock.release()
