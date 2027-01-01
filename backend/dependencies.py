# dependencies.py - wspólne zależności (Depends), których używa wiele routerów.
# Zależność = funkcja albo obiekt, który FastAPI samo "dostarcza" do endpointu
# przed jego uruchomieniem (sesja bazy, zalogowany użytkownik).
#
# Zasada importów: ten plik NIE importuje niczego z main.py, auth.py ani notes.py.
# To one importują stąd. Strzałki idą w jedną stronę:
#   main.py -> auth.py, notes.py -> dependencies.py -> database, models, security
# Gdyby szły w kółko (main -> notes -> main), Python wywaliłby ImportError
# ("partially initialized module").

from typing import Annotated

from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from sqlmodel import Session, select

from database import get_session
from models import User
from security import decode_access_token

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


# --- Bramkarz: kto wysłał ten request? -------------------------------------------
# To ZALEŻNOŚĆ (dependency), nie zwykła funkcja: nigdzie jej sami nie wołamy.
# FastAPI wywołuje ją samo przed każdym endpointem z parametrem
# `current_user: CurrentUser`. Łańcuch przy każdym requeście:
#   nagłówek Authorization -> oauth2_scheme (sam token)
#   -> decode_access_token (podpis i "exp" OK? -> nazwa użytkownika)
#   -> baza (czy taki użytkownik istnieje?) -> endpoint dostaje gotowy obiekt User.
# Jeśli któryś krok się nie uda: 401, a kod endpointu w ogóle się NIE wykona.
# Serwer niczego nie "pamięta": sprawdza token przy KAŻDYM requeście od nowa.
# Jest tutaj, a nie w auth.py, bo w kroku 15d użyją go też endpointy notatek.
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
    # Zablokowany: token prawdziwy, ale konto na "czarnej liście" -> 403.
    # Działa OD RAZU, także dla tokenów wydanych przed blokadą, bo przy każdym
    # requeście czytamy użytkownika z bazy (a nie ufamy samemu tokenowi).
    elif not user.is_active:
        raise HTTPException(status_code=403, detail="User is blocked")
    return user


# Skrót, tak jak SessionDep. Parametr `current_user: CurrentUser` w endpoincie
# = "ten endpoint jest chroniony i dostaje zalogowanego użytkownika".
CurrentUser = Annotated[User, Depends(get_current_user)]


# --- Drugi bramkarz: tylko admin --------------------------------------------------
# Zależność, która sama prosi o inną zależność (CurrentUser). FastAPI wywołuje
# je po kolei:
#   1) get_current_user: kim jesteś?       -> 401, gdy brak albo zły token
#   2) get_current_admin: jesteś adminem?  -> 403, gdy rola to nie "admin"
# Dzięki temu nie kopiujemy sprawdzania tokenu: dokładamy tylko JEDEN warunek.
# 403, a nie 401: bramkarz 1 już wie, kim jesteś. 403 = "znam cię, ale nie wolno ci".
def get_current_admin(current_user: CurrentUser) -> User:
    if current_user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin only")
    return current_user


# Skrót: `admin: AdminUser` w endpoincie = "tylko dla admina".
# UWAGA: w Depends musi być get_current_admin, a NIE get_current_user.
# Z get_current_user wszedłby każdy zalogowany, a test 403 to wyłapie.
AdminUser = Annotated[User, Depends(get_current_admin)]
