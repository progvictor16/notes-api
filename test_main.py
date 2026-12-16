# test_main.py - automatyczne testy API.
# Uruchamianie: python -m pytest
# pytest sam znajduje pliki test_*.py i funkcje test_*, uruchamia je po kolei
# i pokazuje, które przeszły (passed), a które nie (failed).

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from database import get_session
from main import app


# --- Fixture ---------------------------------------------------------------------
# Fixture = funkcja, która PRZYGOTOWUJE coś przed testem i SPRZĄTA po nim.
# Test, który ma parametr `client`, dostaje to, co ta fixture zwróci w yield
# (pytest łączy je po nazwie: name="client").
# Każdy test dostaje NOWĄ, pustą bazę, więc testy nie wpływają na siebie
# i nigdy nie dotykają prawdziwego notes.db.
@pytest.fixture(name="client")
def client_fixture():
    # 1. baza w pamięci RAM ("sqlite://" bez nazwy pliku = w pamięci)
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        # StaticPool: jedno wspólne połączenie. Bez tego każde połączenie
        # widziałoby własną, pustą bazę w pamięci.
        poolclass=StaticPool,
    )
    # 2. utwórz tabele w tej pustej bazie
    # (TestClient nie odpala @app.on_event("startup"), więc robimy to sami)
    SQLModel.metadata.create_all(engine)

    with Session(engine) as session:
        # 3. podmień get_session na sesję testową
        # dependency_overrides = "zamiast tej zależności użyj tej" (dubler aktora).
        # Endpointy dalej proszą o SessionDep, ale dostają sesję z bazy w pamięci.
        def get_session_override():
            return session

        app.dependency_overrides[get_session] = get_session_override

        # 4. daj testowi klienta
        # TestClient udaje przeglądarkę: wysyła requesty do app
        # bez uruchamiania serwera.
        # Kod PRZED yield = przygotowanie, yield = tu działa test,
        # kod PO yield = sprzątanie.
        yield TestClient(app)

        # 5. po teście: cofnij podmianę
        # `app` jest jeden na wszystkie testy, a ta sesja zaraz się zamknie.
        # Sprzątamy, żeby nic nie zostało dla kolejnego testu.
        app.dependency_overrides.clear()


# Fixture "zalogowany victor": zakłada konto, loguje się i zwraca gotowy nagłówek
#   {"Authorization": "Bearer <token>"}  (opaska na festiwal).
# Sama nic nie robi: działa tylko w teście, który poprosi o nią w parametrach.
# Dostaje ten sam `client` co test (pytest podaje go raz), więc victor trafia
# do tej samej, świeżej bazy w pamięci. Działa jak Depends w FastAPI.
# W teście: client.get("/notes", headers=auth_headers) = "pokaż opaskę".
@pytest.fixture
def auth_headers(client: TestClient):
    response = client.post("/users", json={"username": "victor", "password": "kot123"})
    assert response.status_code == 201

    response = client.post("/token", data={"username": "victor", "password": "kot123"})
    assert response.status_code == 200

    token = response.json()["access_token"]

    return {"Authorization": f"Bearer {token}"}


# --- Testy -----------------------------------------------------------------------
# Schemat każdego testu: 1) wyślij request, 2) sprawdź odpowiedź przez assert.
# assert warunek = "to MUSI być prawdą". Jeśli nie jest, test failuje
# i pytest pokazuje, co było, a co miało być.


def test_health(client):
    response = client.get("/health")
    assert response.status_code == 200
    # response.json() zamienia odpowiedź (tekst JSON) na słownik Pythona
    assert response.json() == {"status": "ok"}


def test_create_note(client: TestClient, auth_headers: dict):
    response = client.post(
        "/notes", json={"title": "title", "content": "content"}, headers=auth_headers
    )
    assert response.status_code == 200
    # Nie sprawdzamy konkretnej wartości id (krucha), tylko że baza je nadała.
    assert "id" in response.json()
    assert response.json()["title"] == "title"
    assert response.json()["content"] == "content"


def test_get_note(client: TestClient, auth_headers: dict):
    # Najpierw TWORZYMY notatkę: każdy test zaczyna z pustą bazą.
    response = client.post(
        "/notes", json={"title": "Zakupy", "content": "content"}, headers=auth_headers
    )
    # ID bierzemy z odpowiedzi, zamiast zakładać, że to będzie 1.
    note_id = response.json()["id"]

    response = client.get(f"/notes/{note_id}", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["title"] == "Zakupy"


def test_get_note_not_found(client: TestClient, auth_headers: dict):
    # 9999 = ID, którego na pewno nie ma w świeżej, pustej bazie.
    response = client.get("/notes/9999", headers=auth_headers)
    assert response.status_code == 404


def test_update_note(client: TestClient, auth_headers: dict):
    response = client.post(
        "/notes", json={"title": "title", "content": "content"}, headers=auth_headers
    )
    assert response.status_code == 200
    note_id = response.json()["id"]

    response = client.put(
        f"/notes/{note_id}",
        json={"title": "title1", "content": "content1"},
        headers=auth_headers,
    )
    assert response.status_code == 200
    # Sprawdzamy EFEKT: dane naprawdę się zmieniły, a nie tylko kod 200.
    assert response.json()["title"] == "title1"
    assert response.json()["content"] == "content1"


def test_delete_note(client: TestClient, auth_headers: dict):
    response = client.post(
        "/notes", json={"title": "title", "content": "content"}, headers=auth_headers
    )
    assert response.status_code == 200
    note_id = response.json()["id"]

    response = client.delete(f"/notes/{note_id}", headers=auth_headers)
    assert response.status_code == 200

    # EFEKT usunięcia: ta sama notatka już nie istnieje -> 404.
    response = client.get(f"/notes/{note_id}", headers=auth_headers)
    assert response.status_code == 404


def test_invalid_id(client: TestClient, auth_headers: dict):
    # "abc" to nie int -> FastAPI samo zwraca 422 (błąd walidacji),
    # dzięki typowi `note_id: int` w endpoincie.
    response = client.get("/notes/abc", headers=auth_headers)
    assert response.status_code == 422


# --- Testy właściciela notatek -------------------------------------------------------
# Pilnują ochrony: bez tokenu 401, a cudzej notatki nie widać i nie da się ruszyć.
# Sprawdzone "na zepsutym kodzie": po usunięciu filtra właściciela te testy failują.


def test_notes_require_token(client: TestClient):
    # Bez opaski: celowo BEZ auth_headers i BEZ headers= -> bramkarz nie wpuszcza.
    response = client.post("/notes", json={"title": "title", "content": "content"})
    assert response.status_code == 401


def test_cannot_see_other_users_note(client: TestClient, auth_headers: dict):
    # 1. victor (auth_headers) tworzy notatkę
    response = client.post(
        "/notes", json={"title": "title", "content": "content"}, headers=auth_headers
    )
    assert response.status_code == 200
    note_id = response.json()["id"]

    # 2. awa zakłada konto i się loguje. Fixture daje tylko victora,
    #    więc opaskę awy budujemy sami, tak samo jak robi to auth_headers.
    response = client.post("/users", json={"username": "awa", "password": "awa"})
    assert response.status_code == 201

    # /token przyjmuje FORMULARZ (data=), nie JSON: tak wymaga OAuth2.
    response = client.post("/token", data={"username": "awa", "password": "awa"})
    assert response.status_code == 200

    awa_token = response.json()["access_token"]
    awa_headers = {"Authorization": f"Bearer {awa_token}"}

    # 3. lista awy jest pusta: notatki victora tam nie ma.
    #    Sam status 200 by nie wystarczył: przeszedłby też na zepsutym kodzie.
    response = client.get("/notes", headers=awa_headers)
    assert response.status_code == 200
    assert response.json() == []

    # 4. awa wchodzi w notatkę victora po ID -> 404 (a nie 403, patrz find_note)
    response = client.get(f"/notes/{note_id}", headers=awa_headers)
    assert response.status_code == 404


def test_cannot_modify_other_users_note(client: TestClient, auth_headers: dict):
    # 1. victor (auth_headers) tworzy notatkę
    response = client.post(
        "/notes", json={"title": "title", "content": "content"}, headers=auth_headers
    )
    # Najpierw status, potem dane: przy błędzie zobaczymy czytelne
    # "assert 401 == 200" zamiast mylącego KeyError: 'id'.
    assert response.status_code == 200
    note_id = response.json()["id"]

    # 2. awa zakłada konto i się loguje
    response = client.post("/users", json={"username": "awa", "password": "awa"})
    assert response.status_code == 201

    response = client.post("/token", data={"username": "awa", "password": "awa"})
    assert response.status_code == 200

    awa_token = response.json()["access_token"]
    awa_headers = {"Authorization": f"Bearer {awa_token}"}

    # 3. awa próbuje ZMIENIĆ notatkę victora -> 404
    response = client.put(
        f"/notes/{note_id}",
        json={"title": "title2", "content": "content2"},
        headers=awa_headers,
    )
    assert response.status_code == 404

    # 4. awa próbuje USUNĄĆ notatkę victora -> 404
    response = client.delete(f"/notes/{note_id}", headers=awa_headers)
    assert response.status_code == 404

    # 5. EFEKT: victor dalej ma swoją notatkę, niezmienioną.
    #    Opaska victora (auth_headers), bo to on jest właścicielem.
    #    Same 404 wyżej nie wystarczą: endpoint mógłby zwrócić 404,
    #    a i tak wcześniej zmienić albo usunąć notatkę.
    response = client.get(f"/notes/{note_id}", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["title"] == "title"


# --- Testy użytkowników ------------------------------------------------------------
# `client: TestClient` to podpowiedź typu: VS Code wie, czym jest client,
# i podpowiada jego metody. Działa tak samo jak samo `client`.


def test_create_user(client: TestClient):
    response = client.post("/users", json={"username": "victor", "password": "kot123"})
    # 201 = Created (ustawione przez status_code=201 w endpoincie).
    assert response.status_code == 201

    # Odpowiedź zawiera nazwę, którą wysłaliśmy.
    assert response.json()["username"] == "victor"

    # Test BEZPIECZEŃSTWA: sprawdzamy, czego w odpowiedzi NIE MA.
    # response.json() to słownik, np. {"id": 1, "username": "victor"}.
    # `"klucz" not in słownik` = True, gdy słownik NIE ma takiego klucza.
    # Gdyby ktoś kiedyś usunął response_model=UserPublic, hash wyciekłby
    # w odpowiedzi, a ten test od razu by to złapał.
    assert "password" not in response.json()

    assert "hashed_password" not in response.json()


def test_create_user_duplicate(client: TestClient):
    # Każdy test ma pustą bazę (fixture), więc pierwszego użytkownika
    # musimy utworzyć sami. Ten z /docs siedzi w notes.db, którego test nie widzi.
    response = client.post("/users", json={"username": "victor", "password": "kot123"})
    assert response.status_code == 201

    # Ta sama nazwa drugi raz -> endpoint ma odmówić.
    response = client.post("/users", json={"username": "victor", "password": "kot123"})
    assert response.status_code == 409


# --- Testy logowania -------------------------------------------------------------
# Kolejność jak w prawdziwej aplikacji: najpierw rejestracja (POST /users),
# potem logowanie (POST /token), które dopiero WYDAJE token.
# Uwaga: /users przyjmuje JSON (json=), a /token FORMULARZ (data=),
# bo tak wymaga standard OAuth2 (OAuth2PasswordRequestForm).


def test_login(client: TestClient):
    # Pusta baza w teście, więc najpierw zakładamy konto.
    response = client.post("/users", json={"username": "victor", "password": "kot123"})
    assert response.status_code == 201

    response = client.post("/token", data={"username": "victor", "password": "kot123"})
    assert response.status_code == 200

    # Nie sprawdzamy dokładnej wartości tokenu: zawiera czas wygaśnięcia,
    # więc za każdym razem jest inny. Sprawdzamy, że JEST i ma dobry typ.
    assert "access_token" in response.json()
    assert response.json()["token_type"] == "bearer"


def test_login_wrong_password(client: TestClient):
    response = client.post("/users", json={"username": "victor", "password": "kot123"})
    assert response.status_code == 201

    # Użytkownik istnieje, ale hasło jest inne -> 401.
    response = client.post("/token", data={"username": "victor", "password": "kot1234"})
    assert response.status_code == 401


def test_login_unknown_user(client: TestClient):
    # Celowo BEZ rejestracji: takiego użytkownika nie ma, user w endpoincie = None.
    # Ten test pilnuje, żeby był ładny 401, a nie 500 (błąd z user.username w logu).
    response = client.post("/token", data={"username": "victor", "password": "kot1234"})
    assert response.status_code == 401


# --- Testy chronionego endpointu /users/me ---------------------------------------
# Request ma 3 części: adres ("/users/me"), NAGŁÓWKI (headers) i body (json=/data=).
# Nagłówki to "informacje na kopercie", m.in. kto pyta. Token jedzie w nagłówku
# Authorization jako "Bearer <token>" (Bearer = "okaziciel": kto ma token, ma dostęp).
# Nigdy w adresie: adresy trafiają do logów i historii przeglądarki.


def test_read_current_user(client: TestClient):
    response = client.post("/users", json={"username": "victor", "password": "kot1234"})
    assert response.status_code == 201

    response = client.post("/token", data={"username": "victor", "password": "kot1234"})
    assert response.status_code == 200

    token = response.json()["access_token"]

    # headers= niczego nie sprawdza, tylko WYSYŁA token. Sprawdzają asserty niżej.
    # f"Bearer {token}" -> "Bearer eyJhbGci..." (f-string wstawia wartość zmiennej).
    response = client.get("/users/me", headers={"Authorization": f"Bearer {token}"})
    # Najpierw status, potem treść: przy 401 zobaczymy czytelne "401 == 200"
    # zamiast mylącego KeyError: 'username'.
    assert response.status_code == 200
    assert response.json()["username"] == "victor"


def test_read_current_user_without_token(client: TestClient):
    # Konto istnieje i logowanie się udało...
    response = client.post("/users", json={"username": "victor", "password": "kot1234"})
    assert response.status_code == 201

    response = client.post("/token", data={"username": "victor", "password": "kot1234"})
    assert response.status_code == 200

    # ...ale bez nagłówka serwer nie wie, kto pyta (niczego nie pamięta) -> 401.
    # To odpowiedź oauth2_scheme: "Not authenticated".
    response = client.get("/users/me")
    assert response.status_code == 401


def test_read_current_user_invalid_token(client: TestClient):
    response = client.post("/users", json={"username": "victor", "password": "kot1234"})
    assert response.status_code == 201

    response = client.post("/token", data={"username": "victor", "password": "kot1234"})
    assert response.status_code == 200

    # Nagłówek jest, ale z podróbką zamiast tokenu. oauth2_scheme go przepuszcza,
    # odrzuca dopiero decode_access_token -> 401 "Could not validate credentials".
    # W body 401 nie ma "username", więc sprawdzamy tylko status.
    response = client.get("/users/me", headers={"Authorization": "Bearer abc"})
    assert response.status_code == 401
