from getpass import getpass
from sqlalchemy.exc import IntegrityError
from database import SessionLocal, Base, engine
from models import User
from auth import hash_password
from dispatch import lock_dispatch, dispatch_pending


def create_staff():
    role = input("Рөлді таңдаңыз (admin/courier): ").strip().lower()
    if role not in ["admin", "courier"]:
        print("Рөл дұрыс емес")
        return
    name = input("Аты: ").strip()
    email = input("Email: ").strip().lower()
    phone = input("Телефон: ").strip()
    if not name or "@" not in email:
        print("Мәліметтер дұрыс емес")
        return
    password = getpass("Құпиясөз: ")
    if not 8 <= len(password) <= 128:
        print("Құпиясөз 8–128 таңбалы болуы керек")
        return
    if password != getpass("Құпиясөзді қайталаңыз: "):
        print("Құпиясөздер сәйкес келмейді")
        return
    hashed = hash_password(password)
    Base.metadata.create_all(bind=engine)
    with SessionLocal() as db:
        lock_dispatch(db)
        if db.query(User).filter(User.email == email).first():
            print("Бұл Email бұрын тіркелген")
            return
        db.add(User(name=name, email=email, phone=phone, password_hash=hashed, role=role))
        try:
            assigned = dispatch_pending(db) if role == "courier" else 0
            db.commit()
        except IntegrityError:
            db.rollback()
            print("Аккаунтты құру мүмкін болмады")
            return
        print("Аккаунт сәтті құрылды!", email, role)
        if assigned:
            print("Автоматты тағайындалған тапсырыстар:", assigned)


if __name__ == "__main__":
    create_staff()
