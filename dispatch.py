
from sqlalchemy import select, update, text
from models import User, Order, TrackingHistory


ACTIVE = (
    "Курьер тағайындалды",
    "Курьерге берілді",
    "Жолда"
)


def ensure_availability(db):
    db.execute(text("""
        CREATE TABLE IF NOT EXISTS courier_availability (
            courier_id INTEGER PRIMARY KEY,
            online INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY (courier_id) REFERENCES users(id)
        )
    """))


def lock_dispatch(db):
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(20261209)"))
        return

    db.execute(
        update(User)
        .where(User.id == -1)
        .values(role=User.role)
    )


def dispatch_pending(db):
    ensure_availability(db)
    db.flush()

    busy = set(db.scalars(
        select(Order.courier_id).where(
            Order.courier_id.is_not(None),
            Order.status.in_(ACTIVE)
        )
    ).all())

    online = set(db.execute(text("""
        SELECT courier_id
        FROM courier_availability
        WHERE online = 1
    """)).scalars().all())

    couriers = db.scalars(
        select(User).where(
            User.role == "courier"
        ).order_by(User.id)
    ).all()

    free = [
        c for c in couriers
        if c.id in online and c.id not in busy
    ]

    if not free:
        return 0

    waiting = db.scalars(
        select(Order).where(
            Order.courier_id.is_(None),
            Order.status == "Қабылданды"
        ).order_by(Order.id).limit(len(free))
    ).all()

    for order, courier in zip(waiting, free):

        order.courier_id = courier.id
        order.status = "Курьер тағайындалды"

        db.add(TrackingHistory(
            order_id=order.id,
            status=order.status,
            location="Курьер автоматты тағайындалды"
        ))

    db.flush()

    return len(waiting)

