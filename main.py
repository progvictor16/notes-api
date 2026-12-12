# main.py - serce aplikacji: tu powstaje API i wszystkie endpointy.
# Uruchamianie: fastapi dev main.py  ->  dokumentacja w przeglądarce: /docs

# --- Importy -----------------------------------------------------------------
# Kolejność (pilnuje jej Ruff): 1) biblioteka standardowa Pythona,
# 2) zainstalowane pakiety (pip), 3) nasze własne pliki. Grupy oddziela pusta linia.
import logging  # logi: "dziennik" aplikacji z czasem i poziomem ważności
import time  # stoper do mierzenia, ile trwa request
from pathlib import Path  # ścieżki do plików niezależne od systemu
from typing import Annotated  # pozwala "dokleić" do typu dodatkowe informacje

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from fastapi.staticfiles import StaticFiles
from sqlmodel import Session, select

from database import create_db_and_tables, get_session
from models import Note, NoteCreate, Token, User, UserCreate, UserPublic
from security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)

# Skrót: "sesja bazy, którą FastAPI samo stworzy przez get_session".
# Gdy endpoint ma parametr `session: SessionDep`, FastAPI przed wywołaniem
# endpointu woła get_session() i podaje wynik (to jest Dependency Injection).
# Dzięki temu nie piszemy w każdym endpoincie `Depends(get_session)` od nowa.
SessionDep = Annotated[Session, Depends(get_session)]


# "Czytnik nagłówka" z tokenem. Robi dwie rzeczy:
# 1) z requestu bierze nagłówek "Authorization: Bearer eyJ..." i oddaje sam token
#    (bez słowa "Bearer"). Gdy nagłówka nie ma -> od razu 401 "Not authenticated".
# 2) tokenUrl="token" mówi /docs, gdzie się logować: stąd przycisk "Authorize".
oauth2_scheme = OAuth2PasswordBearer(tokenUrl="token")

# --- Logi --------------------------------------------------------------------
# basicConfig ustawia logi RAZ dla całego programu:
# - level=INFO: pokazuj INFO, WARNING, ERROR (ukryj szczegółowe DEBUG)
# - format: jak wygląda linijka, np. "2026-12-03 13:51:05 WARNING main: ..."
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)

# Logger tego pliku. __name__ to nazwa modułu ("main"), więc w logach widać,
# z którego pliku przyszła wiadomość.
logger = logging.getLogger(__name__)

# Obiekt aplikacji. Wszystkie @app.get/post/... "przyczepiają" endpointy do niego.
app = FastAPI()

# Frontend (folder frontend/: HTML, CSS, JS) serwowany pod adresem /app.
# Ten sam adres co API = przeglądarka nie blokuje requestów (brak problemu CORS).
# html=True: wejście na /app/ zwraca frontend/index.html.
# Path(__file__).parent = folder, w którym leży main.py (działa z każdego miejsca).
FRONTEND_DIR = Path(__file__).parent / "frontend"
app.mount("/app", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")


# --- Middleware ----------------------------------------------------------------
# Middleware to "ochroniarz na wejściu": przechodzi przez niego KAŻDY request,
# zanim trafi do endpointu i zaraz po tym, jak endpoint odpowie.
# Tu używamy go do zalogowania każdego requestu razem z czasem trwania.
@app.middleware("http")
async def log_requests(request: Request, call_next):
    # Start stopera (w sekundach). perf_counter jest dokładny do pomiaru czasu.
    start_time = time.perf_counter()

    # call_next przekazuje request dalej, do właściwego endpointu.
    # await = poczekaj, aż endpoint skończy. W `response` jest gotowa odpowiedź.
    response = await call_next(request)

    # Ile minęło: (teraz - start) w sekundach, * 1000 = milisekundy.
    # Nazwa NIE może być `time`, bo zasłoniłaby moduł time (UnboundLocalError).
    time_ms = (time.perf_counter() - start_time) * 1000

    # Szablon + wartości: każdy znacznik dostaje kolejną wartość po przecinku.
    # %s = wstaw jako tekst, %.1f = liczba z 1 miejscem po przecinku.
    # Wynik np.: "GET /notes 200 2.4ms"
    logger.info(
        "%s %s %s %.1fms",
        request.method,  # GET / POST / PUT / DELETE
        request.url.path,  # np. /notes/5
        response.status_code,  # kod z ODPOWIEDZI (request go jeszcze nie zna)
        time_ms,
    )

    # Bez tego przeglądarka nie dostałaby żadnej odpowiedzi.
    return response


# --- Funkcje pomocnicze ------------------------------------------------------------
# Szuka notatki po ID albo kończy request błędem 404.
# Wydzielona, bo 3 endpointy (GET jednej, PUT, DELETE) robią to samo (zasada DRY:
# Don't Repeat Yourself, czyli nie powtarzaj tego samego kodu).
def find_note(note_id: int, session: Session):
    # session.get(Model, id) = "daj mi wiersz z tej tabeli o tym kluczu głównym".
    # Zwraca obiekt Note albo None, gdy takiego ID nie ma.
    note = session.get(Note, note_id)
    if not note:
        # WARNING, a nie ERROR: aplikacja działa dobrze, to klient pyta o coś,
        # czego nie ma. Logujemy note_id, bo `note` jest tu zawsze None.
        logger.warning("Note %s not found", note_id)
        # raise przerywa funkcję ORAZ endpoint, który ją wywołał.
        # FastAPI zamienia HTTPException na odpowiedź 404 z JSON-em {"detail": ...}.
        raise HTTPException(status_code=404, detail="Note not found")
    return note


# --- Bramkarz: kto wysłał ten request? -------------------------------------------
# To ZALEŻNOŚĆ (dependency), nie zwykła funkcja: nigdzie jej sami nie wołamy.
# FastAPI wywołuje ją samo przed każdym endpointem z parametrem
# `current_user: CurrentUser`. Łańcuch przy każdym requeście:
#   nagłówek Authorization -> oauth2_scheme (sam token)
#   -> decode_access_token (podpis i "exp" OK? -> nazwa użytkownika)
#   -> baza (czy taki użytkownik istnieje?) -> endpoint dostaje gotowy obiekt User.
# Jeśli któryś krok się nie uda: 401, a kod endpointu w ogóle się NIE wykona.
# Serwer niczego nie "pamięta": sprawdza token przy KAŻDYM requeście od nowa.
def get_current_user(
    token: Annotated[str, Depends(oauth2_scheme)],
    session: SessionDep,
) -> User:
    # Jeden błąd tworzony raz, rzucany w dwóch miejscach niżej.
    # Ten sam komunikat w obu przypadkach: nie zdradzamy, CO było nie tak.
    credentials_error = HTTPException(
        status_code=401,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    # None = podróbka, wygasły token, śmieci zamiast tokenu albo brak "sub".
    username = decode_access_token(token)
    if username is None:
        raise credentials_error

    # Token może być prawdziwy (dobry podpis, nie wygasł), a konta już nie ma,
    # np. zostało usunięte. Dlatego sprawdzamy jeszcze bazę.
    user = session.exec(select(User).where(User.username == username)).first()
    if not user:
        raise credentials_error
    return user


# Skrót, tak jak SessionDep. Parametr `current_user: CurrentUser` w endpoincie
# = "ten endpoint jest chroniony i dostaje zalogowanego użytkownika".
CurrentUser = Annotated[User, Depends(get_current_user)]


# --- Start aplikacji ----------------------------------------------------------------
# Uruchamia się raz, przy starcie serwera: tworzy plik bazy i tabele, jeśli ich nie ma.
# (on_event jest "deprecated", czyli przestarzałe; nowszy sposób to lifespan.
# Działa, stąd tylko ostrzeżenie DeprecationWarning w testach.)
# Uwaga: TestClient bez `with` NIE odpala startupu, dlatego testy tworzą tabele same.
@app.on_event("startup")
def on_startup():
    create_db_and_tables()


# --- Endpointy -----------------------------------------------------------------------
# Dekorator @app.METODA("ścieżka") mówi:
# "gdy przyjdzie taki request, uruchom tę funkcję".
# GET = odczyt, POST = tworzenie, PUT = zamiana całości, DELETE = usunięcie.
# To, co funkcja zwraca (słownik, obiekt, lista), FastAPI zamienia na JSON.


# Prosty endpoint "czy serwer żyje?" - używany np. przez monitoring i hosting w chmurze.
@app.get("/health")
def health_check():
    return {"status": "ok"}


# Rejestracja użytkownika.
# response_model=UserPublic = "tarcza": cokolwiek funkcja zwróci, w odpowiedzi
# wyjdą TYLKO pola z UserPublic (id, username). Zwracamy cały obiekt User
# (z hashem), ale hash nigdy nie trafi do klienta.
# status_code=201 = "Created": utworzono nowy zasób (dokładniejsze niż 200).
# Uwaga na nazwy: `user` (małe) to dane z requestu (UserCreate, ze zwykłym
# hasłem), `User` (duże) to model tabeli.
@app.post("/users", response_model=UserPublic, status_code=201)
def create_user(user: UserCreate, session: SessionDep):
    # Czy ta nazwa jest już zajęta?
    # select(User).where(...) = "daj użytkowników, GDZIE username równa się...",
    # .first() = pierwszy znaleziony albo None, gdy nikogo takiego nie ma.
    existing = session.exec(select(User).where(User.username == user.username)).first()

    if existing:
        # 409 Conflict = "taki zasób już istnieje" (a nie 404 = "nie ma").
        raise HTTPException(status_code=409, detail="Username already taken")

    # Hasło od razu zamieniamy na hash. Zwykłe hasło nigdy nie dotyka bazy.
    new_user = User(
        username=user.username, hashed_password=hash_password(user.password)
    )

    session.add(new_user)
    session.commit()  # tu baza nadaje id
    session.refresh(new_user)  # pobierz nadane id
    # Logujemy nazwę, NIGDY hasło: logi czyta wiele osób i narzędzi,
    # a hasło w logach to wyciek tak samo jak hasło w bazie.
    logger.info("Created user %s", new_user.username)
    return new_user


# "Kim jestem?" Pierwszy chroniony endpoint.
# Całą pracę (token, podpis, baza) robi CurrentUser, zanim ta funkcja ruszy,
# więc wystarczy zwrócić gotowego użytkownika.
# response_model=UserPublic: w odpowiedzi tylko id i username, bez hashed_password.
@app.get("/users/me", response_model=UserPublic)
def read_current_user(current_user: CurrentUser):
    return current_user


# Tworzenie notatki.
# `note: NoteCreate` = FastAPI czyta JSON z body requestu i sprawdza go modelem
# NoteCreate (title i content muszą być tekstem). Złe dane -> automatycznie 422.
@app.post("/notes")
def create_note(note: NoteCreate, session: SessionDep):
    # Z danych wejściowych (bez id) robimy obiekt tabeli Note. id = None na razie.
    new_note = Note(title=note.title, content=note.content)
    session.add(new_note)  # "dodaj do poczekalni" (jak git add)
    session.commit()  # zapisz naprawdę w bazie (jak git commit) - tu baza nadaje id
    session.refresh(new_note)  # pobierz z bazy aktualne dane, czyli nadane id
    # Log PO commit: logujemy dopiero to, co naprawdę się udało.
    logger.info("Created note %s", new_note.id)
    return new_note


# Lista wszystkich notatek.
# select(Note) = zapytanie "SELECT * FROM note", session.exec je wykonuje,
# .all() zbiera wszystkie wyniki w listę.
@app.get("/notes")
def get_notes(session: SessionDep):
    return session.exec(select(Note)).all()


# Jedna notatka po ID.
# {note_id} w ścieżce trafia do parametru note_id. Typ `int` sprawia, że FastAPI
# samo zamieni "5" na 5, a dla "abc" zwróci 422 (zamiast wywalić serwer 500).
@app.get("/notes/{note_id}")
def get_note(note_id: int, session: SessionDep):
    note = find_note(note_id, session)  # 404, jeśli nie ma
    return note


# Aktualizacja notatki (PUT = podmień wszystkie pola).
# Dostajemy ID z adresu i nowe dane z body (ten sam model co przy tworzeniu).
@app.put("/notes/{note_id}")
def modify_note(note_id: int, updated_note: NoteCreate, session: SessionDep):
    note = find_note(note_id, session)
    # Zmieniamy pola ISTNIEJĄCEGO obiektu (a nie podmieniamy zmiennej `note`),
    # dzięki temu sesja wie, który wiersz w bazie zaktualizować.
    note.title = updated_note.title
    note.content = updated_note.content
    session.add(note)
    session.commit()
    session.refresh(note)
    logger.info("Modified note %s", note_id)
    return note


# Usunięcie notatki. Zwracamy usuniętą notatkę, żeby klient widział, co zniknęło.
@app.delete("/notes/{note_id}")
def delete_note(note_id: int, session: SessionDep):
    note = find_note(note_id, session)
    session.delete(note)  # oznacz do usunięcia
    session.commit()  # usuń naprawdę
    logger.info("Deleted note %s", note_id)
    return note


# Logowanie: login + hasło -> token JWT ("opaska na festiwalu").
# Z tokenem klient wysyła kolejne requesty i nie podaje już hasła.
# Ścieżka /token i formularz zamiast JSON-a to wymóg standardu OAuth2,
# dzięki temu działa przycisk "Authorize" w /docs (krok 15c).
@app.post("/token", response_model=Token)
def login(
    # OAuth2PasswordRequestForm = formularz z polami username i password
    # (plus opcjonalne scope, client_id, client_secret, których nie używamy).
    # Depends() z pustymi nawiasami = "FastAPI, zbuduj ten obiekt sam
    # z danych formularza w requeście".
    # form_data = to, co ktoś WPISAŁ. Zawsze istnieje.
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
    session: SessionDep,
):
    # user = to, co znaleźliśmy w BAZIE. Gdy takiej nazwy nie ma, user to None.
    user = session.exec(select(User).where(User.username == form_data.username)).first()

    # `or` jest "leniwy": jeśli `not user` jest True (brak użytkownika),
    # Python NIE sprawdza dalszej części, więc user.hashed_password
    # nie wywali się na None. Dlatego `not user` musi stać pierwsze.
    # verify_password(wpisane hasło z formularza, hash z bazy).
    if not user or not verify_password(form_data.password, user.hashed_password):
        # form_data.username, a nie user.username: user może tu być None.
        # Nieudane logowania logujemy, żeby widzieć np. zgadywanie haseł.
        logger.warning("Failed login for %s", form_data.username)
        # 401 Unauthorized = "nie wiem, kim jesteś".
        # TEN SAM komunikat dla złego loginu i złego hasła: atakujący nie
        # dowie się, które nazwy użytkowników istnieją.
        # Nagłówek WWW-Authenticate: Bearer mówi klientowi, jak się uwierzytelnić
        # (wymóg standardu przy 401).
        raise HTTPException(
            status_code=401,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    # Tu user NA PEWNO istnieje i hasło się zgadza (inaczej raise wyżej
    # przerwałby funkcję), więc można bezpiecznie użyć user.username.
    token = create_access_token(user.username)
    logger.info("User %s logged in", user.username)
    # Słownik pasuje do modelu Token (response_model), więc FastAPI go przepuści.
    return {"access_token": token, "token_type": "bearer"}
