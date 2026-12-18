# admin.py - zaplecze: endpointy tylko dla admina, pod adresem /admin.
# Osobny plik i osobne adresy, zamiast "poluzowania" zwykłych /notes:
# zwykłe drzwi (notes.py) dalej wpuszczają każdego tylko do SWOICH notatek,
# a zaplecze ma własne drzwi z własnym bramkarzem (AdminUser).

from fastapi import APIRouter
from sqlmodel import select

from dependencies import AdminUser, SessionDep
from models import Note, User, UserPublic

# prefix="/admin": "/users" niżej to tak naprawdę /admin/users.
# tags=["admin"]: w /docs te endpointy są w osobnej sekcji "admin".
router = APIRouter(prefix="/admin", tags=["admin"])


# `admin: AdminUser` w KAŻDYM endpoincie tego pliku. Nie używamy tej zmiennej
# w środku, ale jej obecność w parametrach każe FastAPI uruchomić bramkarzy:
#   brak/zły token -> 401,  zalogowany, ale nie admin -> 403.
# Bez tego parametru endpoint byłby otwarty dla każdego.


# Lista wszystkich użytkowników (GET /admin/users).
# response_model=list[UserPublic] = lista, w której każdy użytkownik ma tylko
# id, username i role. Bez tego do przeglądarki poleciałyby hashe haseł.
@router.get("/users", response_model=list[UserPublic])
def get_users(session: SessionDep, admin: AdminUser):
    return session.exec(select(User)).all()


# Wszystkie notatki WSZYSTKICH użytkowników (GET /admin/notes).
# Celowo BEZ .where(Note.user_id == ...): admin widzi całość.
# .all() jest konieczne: samo session.exec(...) to "bilet do szatni",
# a nie lista notatek (FastAPI zwróciłoby wtedy wewnętrzne śmieci).
@router.get("/notes")
def get_all_notes(session: SessionDep, admin: AdminUser):
    return session.exec(select(Note)).all()
