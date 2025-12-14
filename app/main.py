from fastapi import FastAPI, Request, Depends, Form
from fastapi.responses import RedirectResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from .database import Base, engine, get_db
from .models import User, Habit
from .auth import hash_password, verify_password, create_access_token, COOKIE_NAME
from .deps import get_current_user, require_admin

Base.metadata.create_all(bind=engine)

app = FastAPI(title="HabitHQ")
app.mount("/static", StaticFiles(directory="app/static"), name="static")
templates = Jinja2Templates(directory="app/templates")

def redirect(url: str) -> RedirectResponse:
    return RedirectResponse(url=url, status_code=303)

def with_msg(url: str, msg: str) -> RedirectResponse:
    # msg в query param (без cookie, без unicode проблем)
    from urllib.parse import quote
    return redirect(f"{url}?msg={quote(msg)}")

@app.get("/", response_class=HTMLResponse)
def index(request: Request, db: Session = Depends(get_db), msg: str = ""):
    user = get_current_user(request, db)
    return templates.TemplateResponse("index.html", {"request": request, "user": user, "msg": msg})

@app.get("/register", response_class=HTMLResponse)
def register_page(request: Request, db: Session = Depends(get_db), msg: str = ""):
    if get_current_user(request, db):
        return redirect("/dashboard")
    return templates.TemplateResponse("register.html", {"request": request, "error": None, "msg": msg})

@app.post("/register")
def register(
    request: Request,
    email: str = Form(...),
    username: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    email = email.strip().lower()
    username = username.strip()

    if db.query(User).filter(User.email == email).first():
        return templates.TemplateResponse("register.html", {"request": request, "error": "Email вже зайнятий.", "msg": ""})
    if db.query(User).filter(User.username == username).first():
        return templates.TemplateResponse("register.html", {"request": request, "error": "Username вже зайнятий.", "msg": ""})

    u = User(email=email, username=username, hashed_password=hash_password(password), is_active=True, is_admin=False)
    db.add(u)
    db.commit()

    token = create_access_token(subject=email)
    resp = with_msg("/dashboard", "Акаунт створено ✅")
    resp.set_cookie(COOKIE_NAME, token, httponly=True, samesite="lax")
    return resp

@app.get("/login", response_class=HTMLResponse)
def login_page(request: Request, db: Session = Depends(get_db), msg: str = ""):
    if get_current_user(request, db):
        return redirect("/dashboard")
    return templates.TemplateResponse("login.html", {"request": request, "error": None, "msg": msg})

@app.post("/login")
def login(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    email = email.strip().lower()
    u = db.query(User).filter(User.email == email).first()
    if not u or not verify_password(password, u.hashed_password):
        return templates.TemplateResponse("login.html", {"request": request, "error": "Невірний email або пароль.", "msg": ""})
    if not u.is_active:
        return templates.TemplateResponse("login.html", {"request": request, "error": "Акаунт заблокований адміністратором.", "msg": ""})

    token = create_access_token(subject=u.email)
    resp = with_msg("/dashboard", "Вхід виконано ✅")
    resp.set_cookie(COOKIE_NAME, token, httponly=True, samesite="lax")
    return resp

@app.post("/logout")
def logout():
    resp = with_msg("/", "Вийшли з акаунту 👋")
    resp.delete_cookie(COOKIE_NAME)
    return resp

@app.get("/dashboard", response_class=HTMLResponse)
def dashboard(request: Request, db: Session = Depends(get_db), msg: str = ""):
    user = get_current_user(request, db)
    if not user:
        return redirect("/login")
    if not user.is_active:
        return with_msg("/login", "Акаунт заблокований.")

    habits = db.query(Habit).filter(Habit.owner_id == user.id).order_by(Habit.id.desc()).all()
    return templates.TemplateResponse("dashboard.html", {"request": request, "user": user, "habits": habits, "msg": msg})

@app.get("/habits/new", response_class=HTMLResponse)
def habit_new_page(request: Request, db: Session = Depends(get_db), msg: str = ""):
    user = get_current_user(request, db)
    if not user:
        return redirect("/login")
    return templates.TemplateResponse("habit_form.html", {"request": request, "user": user, "mode": "create", "habit": None, "error": None, "msg": msg})

@app.post("/habits/new")
def habit_create(
    request: Request,
    title: str = Form(...),
    target_per_day: int = Form(...),
    db: Session = Depends(get_db),
):
    user = get_current_user(request, db)
    if not user:
        return redirect("/login")

    title = title.strip()
    if not title:
        return with_msg("/habits/new", "Title обовʼязковий")

    if target_per_day < 1 or target_per_day > 20:
        return with_msg("/habits/new", "Target має бути 1..20")

    h = Habit(title=title, target_per_day=target_per_day, owner_id=user.id)
    db.add(h)
    db.commit()
    return with_msg("/dashboard", "Звичку додано ✅")

@app.post("/habits/{habit_id}/tick")
def habit_tick(habit_id: int, request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return redirect("/login")

    h = db.query(Habit).filter(Habit.id == habit_id, Habit.owner_id == user.id).first()
    if not h:
        return with_msg("/dashboard", "Не знайдено")

    if h.done_today < h.target_per_day:
        h.done_today += 1
        if h.done_today == h.target_per_day:
            h.streak += 1
    db.commit()
    return with_msg("/dashboard", "Відмічено ✅")

@app.post("/habits/{habit_id}/reset_today")
def habit_reset_today(habit_id: int, request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return redirect("/login")

    h = db.query(Habit).filter(Habit.id == habit_id, Habit.owner_id == user.id).first()
    if h:
        h.done_today = 0
        db.commit()
    return with_msg("/dashboard", "Скинуто на сьогодні")

@app.post("/habits/{habit_id}/delete")
def habit_delete(habit_id: int, request: Request, db: Session = Depends(get_db)):
    user = get_current_user(request, db)
    if not user:
        return redirect("/login")

    h = db.query(Habit).filter(Habit.id == habit_id, Habit.owner_id == user.id).first()
    if h:
        db.delete(h)
        db.commit()
    return with_msg("/dashboard", "Видалено 🗑️")


@app.get("/admin/login", response_class=HTMLResponse)
def admin_login_page(request: Request, db: Session = Depends(get_db), msg: str = ""):
    user = get_current_user(request, db)
    if user and user.is_admin and user.is_active:
        return redirect("/admin/users")
    return templates.TemplateResponse("admin_login.html", {"request": request, "error": None, "msg": msg})

@app.post("/admin/login")
def admin_login(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    email = email.strip().lower()
    u = db.query(User).filter(User.email == email).first()

    if (not u) or (not verify_password(password, u.hashed_password)) or (not u.is_admin) or (not u.is_active):
        return templates.TemplateResponse(
            "admin_login.html",
            {"request": request, "error": "Невірні дані або немає прав.", "msg": ""},
        )

    token = create_access_token(subject=u.email)
    resp = with_msg("/admin/users", "Admin OK ✅")
    resp.set_cookie(COOKIE_NAME, token, httponly=True, samesite="lax")
    return resp


@app.get("/admin/users", response_class=HTMLResponse)
def admin_users(request: Request, db: Session = Depends(get_db), q: str = "", msg: str = ""):
    admin = require_admin(request, db)
    if not admin:
        return redirect("/admin/login")

    query = db.query(User)
    if q.strip():
        s = f"%{q.strip().lower()}%"
        query = query.filter((User.email.ilike(s)) | (User.username.ilike(s)))

    users = query.order_by(User.id.desc()).all()
    return templates.TemplateResponse("admin_users.html", {"request": request, "user": admin, "users": users, "q": q, "msg": msg})

@app.post("/admin/users/{user_id}/toggle_active")
def admin_toggle_active(user_id: int, request: Request, db: Session = Depends(get_db)):
    admin = require_admin(request, db)
    if not admin:
        return redirect("/admin/login")

    u = db.query(User).filter(User.id == user_id).first()
    if u and u.id != admin.id:
        u.is_active = not u.is_active
        db.commit()
    return with_msg("/admin/users", "Статус оновлено")

@app.post("/admin/users/{user_id}/toggle_admin")
def admin_toggle_admin(user_id: int, request: Request, db: Session = Depends(get_db)):
    admin = require_admin(request, db)
    if not admin:
        return redirect("/admin/login")

    u = db.query(User).filter(User.id == user_id).first()
    if u and u.id != admin.id:
        u.is_admin = not u.is_admin
        db.commit()
    return with_msg("/admin/users", "Роль оновлено")

@app.post("/admin/users/{user_id}/reset_password")
def admin_reset_password(user_id: int, request: Request, new_password: str = Form(...), db: Session = Depends(get_db)):
    admin = require_admin(request, db)
    if not admin:
        return redirect("/admin/login")

    u = db.query(User).filter(User.id == user_id).first()
    if u:
        u.hashed_password = hash_password(new_password)
        db.commit()
    return with_msg("/admin/users", "Пароль скинуто ✅")

@app.post("/admin/users/{user_id}/delete")
def admin_delete_user(user_id: int, request: Request, db: Session = Depends(get_db)):
    admin = require_admin(request, db)
    if not admin:
        return redirect("/admin/login")

    u = db.query(User).filter(User.id == user_id).first()
    if u and u.id != admin.id:
        db.delete(u)
        db.commit()
    return with_msg("/admin/users", "Юзера видалено 🗑️")
