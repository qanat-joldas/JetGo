import os

from database import Base, engine, SessionLocal
from models import User
from auth import hash_password

Base.metadata.create_all(bind=engine)

accounts = [
    (
        "Administrator",
        "admin@jetgo.kz",
        "+77000000001",
        "admin",
        "JETGO_ADMIN_PASSWORD"
    ),
    (
        "Courier 1",
        "courier@jetgo.kz",
        "+77000000002",
        "courier",
        "JETGO_COURIER_PASSWORD"
    )
]

with SessionLocal() as db:
    for name, email, phone, role, key in accounts:

        password = os.environ.get(key)

        if not password or len(password) < 12:
            raise RuntimeError("Missing or short password: " + key)

        user = db.query(User).filter(
            User.email == email
        ).first()

        if user:
            if user.role != role:
                raise RuntimeError("Account role conflict: " + email)
            continue

        db.add(User(
            name=name,
            email=email,
            phone=phone,
            password_hash=hash_password(password),
            role=role
        ))

    db.commit()

print("JETGO STAFF READY")
