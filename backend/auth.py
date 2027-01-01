# auth.py - konta i logowanie: rejestracja, logowanie (token JWT), "kim jestem?".
# Ścieżki: POST /users, GET /users/me, POST /token.
# Hashowanie haseł i tworzenie tokenów są w security.py, a bramkarz
# get_current_user w dependencies.py. Tu są tylko endpointy, które z nich korzystają.

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import OAuth2PasswordRequestForm
from sqlmodel import select

from dependencies import CurrentUser, SessionDep
from models import Token, User, UserCreate, UserPublic
from security import create_access_token, hash_password, verify_password

# Logger tego pliku: w logach widać "auth:".
logger = logging.getLogger(__name__)

# Router bez prefix, bo ścieżki są różne (/users..., /token).
# /token musi zostać dokładnie pod tym adresem: wskazuje go tokenUrl="token"
# w dependencies.py (przycisk "Authorize" w /docs).
# tags=["auth"]: w /docs te endpointy są w osobnej sekcji "auth".
router = APIRouter(tags=["auth"])


# Rejestracja użytkownika.
# response_model=UserPublic = "tarcza": cokolwiek funkcja zwróci, w odpowiedzi
# wyjdą TYLKO pola z UserPublic (id, username). Zwracamy cały obiekt User
# (z hashem), ale hash nigdy nie trafi do klienta.
# status_code=201 = "Created": utworzono nowy zasób (dokładniejsze niż 200).
# Uwaga na nazwy: `user` (małe) to dane z requestu (UserCreate, ze zwykłym
# hasłem), `User` (duże) to model tabeli.
@router.post("/users", response_model=UserPublic, status_code=201)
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
@router.get("/users/me", response_model=UserPublic)
def read_current_user(current_user: CurrentUser):
    return current_user


# Logowanie: login + hasło -> token JWT ("opaska na festiwalu").
# Z tokenem klient wysyła kolejne requesty i nie podaje już hasła.
# Ścieżka /token i formularz zamiast JSON-a to wymóg standardu OAuth2,
# dzięki temu działa przycisk "Authorize" w /docs.
@router.post("/token", response_model=Token)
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

    # Zablokowany: hasło dobre, ale wejść nie wolno -> 403 ("znam cię, nie wolno ci").
    # Sprawdzamy to DOPIERO PO haśle: bez hasła nikt nie sprawdzi,
    # które konta są zablokowane (zły login/hasło dalej daje to samo 401).
    if not user.is_active:
        logger.warning("Blocked %s tried to login", user.username)
        raise HTTPException(status_code=403, detail="User is blocked")

    token = create_access_token(user.username)
    logger.info("User %s logged in", user.username)
    # Słownik pasuje do modelu Token (response_model), więc FastAPI go przepuści.
    return {"access_token": token, "token_type": "bearer"}
