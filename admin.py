# admin.py - zaplecze: endpointy tylko dla admina, pod adresem /admin.
# Osobny plik i osobne adresy, zamiast "poluzowania" zwykłych /notes:
# zwykłe drzwi (notes.py) dalej wpuszczają każdego tylko do SWOICH notatek,
# a zaplecze ma własne drzwi z własnym bramkarzem (AdminUser).
import logging

from fastapi import APIRouter, HTTPException
from sqlmodel import Session, select

from dependencies import AdminUser, SessionDep
from models import Note, NoteCreate, User, UserPublic

# prefix="/admin": "/users" niżej to tak naprawdę /admin/users.
# tags=["admin"]: w /docs te endpointy są w osobnej sekcji "admin".
router = APIRouter(prefix="/admin", tags=["admin"])
logger = logging.getLogger(__name__)


# Szuka użytkownika, którego admin chce zmienić (zablokować, odblokować, usunąć).
# Wzór jak find_note w notes.py: "znajdź albo przerwij błędem".
# session: Session, a nie SessionDep: tę funkcję wołamy RĘCZNIE i sesję
# podajemy sami. SessionDep jest dla endpointów, gdzie sesję daje FastAPI.
def find_target_user(user_id: int, session: Session) -> User:
    # session.get(User, id) = szybkie szukanie po kluczu głównym (id).
    user = session.get(User, user_id)
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    # Admina nie wolno zmieniać. To jedno sprawdzenie chroni też przed
    # zablokowaniem/usunięciem SAMEGO SIEBIE, bo wołający też jest adminem.
    if user.role == "admin":
        raise HTTPException(status_code=403, detail="Cannot change an admin")
    return user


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


# Zablokowanie użytkownika (POST /admin/users/{user_id}/block).
# Zablokowany nie zaloguje się, a jego stary token od razu daje 403
# (sprawdza to get_current_user w dependencies.py).
# response_model=UserPublic = sito: w odpowiedzi NIE ma hashed_password.
@router.post("/users/{user_id}/block", response_model=UserPublic)
def block_user(user_id: int, session: SessionDep, admin: AdminUser):
    user = find_target_user(user_id, session)
    user.is_active = False
    session.add(user)
    session.commit()
    session.refresh(user)
    # Audit log: KTÓRY admin, KOGO zablokował. Tu pierwszy raz używamy
    # zmiennej admin w środku funkcji.
    logger.info("Admin %s blocked user %s", admin.username, user.username)
    return user


# Odblokowanie użytkownika (POST /admin/users/{user_id}/unblock).
# To samo co block_user, tylko is_active wraca na True.
@router.post("/users/{user_id}/unblock", response_model=UserPublic)
def unblock_user(user_id: int, session: SessionDep, admin: AdminUser):
    user = find_target_user(user_id, session)
    user.is_active = True
    session.add(user)
    session.commit()
    session.refresh(user)
    logger.info("Admin %s unblocked user %s", admin.username, user.username)
    return user


# Usunięcie użytkownika RAZEM z jego notatkami (DELETE /admin/users/{user_id}).
# status_code=204 = "zrobione, nic nie zwracam": dlatego funkcja nie ma return
# (przy 204 HTTP i tak nie pozwala na treść odpowiedzi).
@router.delete("/users/{user_id}", status_code=204)
def delete_user(user_id: int, session: SessionDep, admin: AdminUser):
    # 404 gdy nie ma, 403 gdy admin (także gdy admin próbuje usunąć siebie).
    # Bez dodatkowych if-ów: pomocnik już to sprawdza, kopie byłyby martwym kodem.
    user = find_target_user(user_id, session)

    # NAJWAŻNIEJSZA linijka dla danych innych: .where(...) wybiera TYLKO notatki
    # tego użytkownika. Bez niego pętla niżej skasowałaby notatki WSZYSTKICH.
    notes = session.exec(select(Note).where(Note.user_id == user.id)).all()

    # Najpierw notatki, potem konto: inaczej zostałyby notatki "sieroty"
    # z user_id kogoś, kogo już nie ma (wymeldowanie z hotelu: najpierw
    # opróżniasz szafkę, potem oddajesz klucz).
    for note in notes:
        session.delete(note)

    session.delete(user)

    # JEDEN commit na końcu: albo znika wszystko, albo nic. Gdyby coś wywaliło
    # się w połowie, baza nie zostanie z usuniętymi notatkami i żywym kontem.
    session.commit()

    # warning, a nie info: usunięcie konta jest NIEODWRACALNE, więc ma się
    # wyróżniać w logach. Audit log: KTO usunął, KOGO i ile notatek.
    logger.warning(
        "Admin %s deleted user %s and %d notes",
        admin.username,
        user.username,
        len(notes),
    )


# Edycja DOWOLNEJ notatki przez admina (PUT /admin/notes/{note_id}),
# np. żeby poprawić obraźliwą treść. Zwykłe PUT /notes/{id} zostaje bez zmian:
# tam każdy edytuje tylko SWOJE (find_note sprawdza właściciela).
# Tu admin może każdą, więc sprawdzamy tylko, czy notatka ISTNIEJE.
@router.put("/notes/{note_id}")
def admin_update_note(
    note_id: int, updated_note: NoteCreate, session: SessionDep, admin: AdminUser
):
    # session.get(Model, id) = szukanie po kluczu głównym: notatka albo None.
    # (Samo session.exec(select(...)) bez .first() to "bilet do szatni",
    # a nie notatka: if not ... nigdy by nie zadziałało.)
    note = session.get(Note, note_id)
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")

    # updated_note = TREŚĆ requestu (body) od klienta: nowy tytuł i treść.
    # user_id NIE zmieniamy: notatka dalej należy do tego samego właściciela.
    note.title = updated_note.title
    note.content = updated_note.content

    session.add(note)
    session.commit()
    session.refresh(note)

    # Audit log: KTÓRY admin, KTÓRĄ notatkę i CZYJĄ. note.user_id bierzemy
    # z bazy, a nie od klienta: log musi mówić prawdę.
    logger.warning(
        "Admin %s edited note %s of user %s", admin.username, note.id, note.user_id
    )
    return note


# Usunięcie DOWOLNEJ notatki przez admina (DELETE /admin/notes/{note_id}).
# 204 = "zrobione, nic nie zwracam", więc bez return.
# Bez parametru z modelem (np. user: UserPublic): FastAPI wziąłby go za treść
# requestu, a właściciela i tak znamy z samej notatki (note.user_id).
@router.delete("/notes/{note_id}", status_code=204)
def admin_delete_note(note_id: int, session: SessionDep, admin: AdminUser):
    note = session.get(Note, note_id)
    if not note:
        raise HTTPException(status_code=404, detail="Note not found")
    session.delete(note)
    session.commit()
    # warning: usunięcie jest nieodwracalne. note.user_id = czyja to była notatka.
    logger.warning(
        "Admin %s deleted note %s of user %s",
        admin.username,
        note_id,
        note.user_id,
    )
