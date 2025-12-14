from .database import Base, engine, SessionLocal
from .models import User
from .auth import hash_password

def main():
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        email = "admin@habithq.local"
        username = "admin"
        pw = "admin12345"

        exists = db.query(User).filter(User.email == email).first()
        if exists:
            print("Admin already exists:", email)
            return

        u = User(email=email, username=username, hashed_password=hash_password(pw), is_admin=True, is_active=True)
        db.add(u)
        db.commit()
        print("Created admin:", email, "password:", pw)
    finally:
        db.close()

if __name__ == "__main__":
    main()
