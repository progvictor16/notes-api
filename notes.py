# notes.py - wszystko o notatkach: endpointy CRUD pod adresem /notes.
# CRUD = Create (POST), Read (GET), Update (PUT), Delete (DELETE).

import logging

from fastapi import APIRouter, HTTPException
from sqlmodel import Session, select

from dependencies import CurrentUser, SessionDep
from models import Note, NoteCreate, User

# Logger tego pliku: w logach widać "notes:", więc wiadomo, skąd przyszła wiadomość.
# basicConfig (format, poziom) ustawia main.py RAZ dla całego programu.
logger = logging.getLogger(__name__)

# APIRouter = "mini-aplikacja" z kawałkiem endpointów. main.py podpina go
# do aplikacji przez app.include_router(...), jak wtyczkę do listwy.
# prefix="/notes": każda ścieżka niżej dostaje "/notes" z przodu,
#   więc "" = /notes, a "/{note_id}" = /notes/{note_id}.
# tags=["notes"]: w /docs te endpointy są w osobnej sekcji "notes".
router = APIRouter(prefix="/notes", tags=["notes"])


# --- Funkcje pomocnicze ------------------------------------------------------------
# Szuka notatki po ID, ale TYLKO wśród notatek danego użytkownika.
# Nie ma takiej albo jest cudza -> kończy request błędem 404.
# Wydzielona, bo 3 endpointy (GET jednej, PUT, DELETE) robią to samo (zasada DRY:
# Don't Repeat Yourself, czyli nie powtarzaj tego samego kodu).
#
# `user: User`, a nie `CurrentUser`: CurrentUser (z Depends) działa tylko
# w parametrach ENDPOINTU, bo to FastAPI je wypełnia. find_note to zwykła
# funkcja, więc endpoint podaje jej gotowego, zalogowanego użytkownika.
def find_note(note_id: int, session: Session, user: User):
    # session.get(Model, id) = "daj mi wiersz z tej tabeli o tym kluczu głównym".
    # Zwraca obiekt Note albo None, gdy takiego ID nie ma.
    note = session.get(Note, note_id)
    # Dwa przypadki, jedna odpowiedź:
    #   not note                -> notatki o tym ID w ogóle nie ma,
    #   note.user_id != user.id -> notatka jest, ale należy do kogoś innego.
    # Cudza notatka daje 404, a nie 403 ("zabronione"): 403 zdradzałoby,
    # że notatka o tym ID istnieje. Obcy nie powinien tego wiedzieć.
    if not note or note.user_id != user.id:
        # WARNING, a nie ERROR: aplikacja działa dobrze, to klient pyta o coś,
        # czego (dla niego) nie ma. Logujemy note_id, bo `note` bywa None.
        logger.warning("Note %s not found", note_id)
        # raise przerywa funkcję ORAZ endpoint, który ją wywołał.
        # FastAPI zamienia HTTPException na odpowiedź 404 z JSON-em {"detail": ...}.
        raise HTTPException(status_code=404, detail="Note not found")
    return note


# --- Endpointy -----------------------------------------------------------------------
# Dekorator @router.METODA("ścieżka") mówi:
# "gdy przyjdzie taki request, uruchom tę funkcję".
# GET = odczyt, POST = tworzenie, PUT = zamiana całości, DELETE = usunięcie.
# To, co funkcja zwraca (słownik, obiekt, lista), FastAPI zamienia na JSON.


# Tworzenie notatki (POST /notes).
# `note: NoteCreate` = FastAPI czyta JSON z body requestu i sprawdza go modelem
# NoteCreate (title i content muszą być tekstem). Złe dane -> automatycznie 422.
@router.post("")
def create_note(note: NoteCreate, session: SessionDep, current_user: CurrentUser):
    # Z danych wejściowych (bez id) robimy obiekt tabeli Note. id = None na razie.
    # Właściciel = zalogowany użytkownik z TOKENU, nigdy z JSON-a od klienta.
    # Gdyby klient mógł wysłać user_id, mógłby podrzucić notatkę komuś innemu.
    new_note = Note(title=note.title, content=note.content, user_id=current_user.id)
    session.add(new_note)  # "dodaj do poczekalni" (jak git add)
    session.commit()  # zapisz naprawdę w bazie (jak git commit) - tu baza nadaje id
    session.refresh(new_note)  # pobierz z bazy aktualne dane, czyli nadane id
    # Log PO commit: logujemy dopiero to, co naprawdę się udało.
    logger.info("Created note %s", new_note.id)
    return new_note


# Lista notatek zalogowanego użytkownika (GET /notes).
# select(Note) = zapytanie "SELECT * FROM note", session.exec je wykonuje,
# .all() zbiera wszystkie wyniki w listę.
# .where(...) = "WHERE user_id = ...": baza oddaje tylko MOJE notatki.
# Note.user_id (z dużej litery, KLASA) = kolumna w zapytaniu, a nie wartość.
@router.get("")
def get_notes(session: SessionDep, current_user: CurrentUser):
    return session.exec(select(Note).where(Note.user_id == current_user.id)).all()


# Jedna notatka po ID (GET /notes/{note_id}).
# {note_id} w ścieżce trafia do parametru note_id. Typ `int` sprawia, że FastAPI
# samo zamieni "5" na 5, a dla "abc" zwróci 422 (zamiast wywalić serwer 500).
@router.get("/{note_id}")
def get_note(note_id: int, session: SessionDep, current_user: CurrentUser):
    note = find_note(note_id, session, current_user)  # 404, jeśli nie ma albo cudza
    return note


# Aktualizacja notatki (PUT /notes/{note_id} = podmień wszystkie pola).
# Dostajemy ID z adresu i nowe dane z body (ten sam model co przy tworzeniu).
@router.put("/{note_id}")
def modify_note(
    note_id: int,
    updated_note: NoteCreate,
    session: SessionDep,
    current_user: CurrentUser,
):
    note = find_note(note_id, session, current_user)
    # Zmieniamy pola ISTNIEJĄCEGO obiektu (a nie podmieniamy zmiennej `note`),
    # dzięki temu sesja wie, który wiersz w bazie zaktualizować.
    note.title = updated_note.title
    note.content = updated_note.content
    session.add(note)
    session.commit()
    session.refresh(note)
    logger.info("Modified note %s", note_id)
    return note


# Usunięcie notatki (DELETE /notes/{note_id}).
# Zwracamy usuniętą notatkę, żeby klient widział, co zniknęło.
@router.delete("/{note_id}")
def delete_note(note_id: int, session: SessionDep, current_user: CurrentUser):
    note = find_note(note_id, session, current_user)
    session.delete(note)  # oznacz do usunięcia
    session.commit()  # usuń naprawdę
    logger.info("Deleted note %s", note_id)
    return note
