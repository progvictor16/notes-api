# test_main.py - automatyczne testy API.
# Uruchamianie: python -m pytest
# pytest sam znajduje pliki test_*.py i funkcje test_*, uruchamia je po kolei
# i pokazuje, które przeszły (passed), a które nie (failed).

import pytest
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select
from sqlmodel.pool import StaticPool

from database import get_session
from main import app
from models import User


# --- Fixture ---------------------------------------------------------------------
# Fixture = funkcja, która PRZYGOTOWUJE coś przed testem i SPRZĄTA po nim.
# Test, który ma parametr `client`, dostaje to, co ta fixture zwróci w yield
# (pytest łączy je po nazwie: name="client").
# Każdy test dostaje NOWĄ, pustą bazę, więc testy nie wpływają na siebie
# i nigdy nie dotykają prawdziwego notes.db.
#
# Dwie fixture zamiast jednej:
#   session -> baza w pamięci i sesja do niej
#   client  -> prosi o session i daje ją aplikacji
# Po co? Żeby test (albo inna fixture, np. admin_headers) mógł dostać TĘ SAMĄ
# sesję co aplikacja i zmienić coś prosto w bazie, z pominięciem API.
# pytest tworzy każdą fixture RAZ na test: kto prosi o `session`, dostaje
# ten sam obiekt, który dostał `client`.
@pytest.fixture(name="session")
def session_fixture():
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
    # Kod PRZED yield = przygotowanie, yield = tu działa test,
    # po teście blok `with` się kończy i zamyka sesję.
    with Session(engine) as session:
        yield session


@pytest.fixture(name="client")
def client_fixture(session: Session):
    # 3. podmień get_session na sesję testową (tę samą, którą dostaje test)
    # dependency_overrides = "zamiast tej zależności użyj tej" (dubler aktora).
    # Endpointy dalej proszą o SessionDep, ale dostają sesję z bazy w pamięci.
    def get_session_override():
        return session

    app.dependency_overrides[get_session] = get_session_override
    # 4. daj testowi klienta
    # TestClient udaje przeglądarkę: wysyła requesty do app
    # bez uruchamiania serwera.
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


# Fixture "zalogowany admin": jak auth_headers, ale z rolą "admin".
# Prosi o DWIE fixture: client (requesty przez API) i session (zapis prosto
# w bazie). Admina nie da się zrobić przez API, więc robimy to, co make_admin.py.
# Sama nazwa "admin" nic nie daje: o uprawnieniach decyduje pole role w bazie.
@pytest.fixture
def admin_headers(client: TestClient, session: Session):
    response = client.post("/users", json={"username": "admin", "password": "admin"})
    assert response.status_code == 201

    # To ta sama sesja, którą dostaje aplikacja (pytest tworzy `session` raz
    # na test), więc zmiana roli jest od razu widoczna dla API.
    user = session.exec(select(User).where(User.username == "admin")).first()
    user.role = "admin"
    session.add(user)
    session.commit()

    response = client.post("/token", data={"username": "admin", "password": "admin"})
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


# --- Testy panelu admina ---------------------------------------------------------
# auth_headers i admin_headers to konta JUŻ założone i zalogowane przez fixture.
# Samo wpisanie ich w nawias testu sprawia, że te konta istnieją w bazie,
# nawet jeśli w środku testu nie używamy zmiennej.


def test_admin_requires_token(client: TestClient):
    # Bez opaski: zatrzymuje bramkarz 1 (get_current_user) -> 401.
    response = client.get("/admin/users")
    assert response.status_code == 401


def test_admin_forbidden_for_user(client: TestClient, auth_headers: dict):
    # victor jest zalogowany, ale ma rolę "user": zatrzymuje bramkarz 2 -> 403.
    # Ten test złapałby AdminUser z Depends(get_current_user) (sprawdzone
    # na zepsutej kopii: wtedy jest 200 zamiast 403).
    response = client.get("/admin/users", headers=auth_headers)
    assert response.status_code == 403


def test_admin_sees_all_users(
    client: TestClient, auth_headers: dict, admin_headers: dict
):
    # auth_headers w nawiasie tylko po to, żeby istniał victor: razem z adminem
    # są 2 konta. Bez niego lista miałaby 1 element.
    response = client.get("/admin/users", headers=admin_headers)
    assert response.status_code == 200
    assert len(response.json()) == 2
    # Test BEZPIECZEŃSTWA: response_model=list[UserPublic] ukrywa hashe haseł.
    for user in response.json():
        assert "hashed_password" not in user


def test_admin_sees_other_users_notes(
    client: TestClient, auth_headers: dict, admin_headers: dict
):
    # 1. victor tworzy notatkę: json = dane (list), headers = kto (koperta).
    #    200, a nie 201: create_note nie ustawia status_code=201.
    response = client.post(
        "/notes", json={"title": "title", "content": "content"}, headers=auth_headers
    )
    assert response.status_code == 200

    # 2. admin widzi CUDZĄ notatkę (zwykły GET /notes pokazałby mu pustą listę).
    response = client.get("/admin/notes", headers=admin_headers)
    assert response.status_code == 200
    assert len(response.json()) == 1
    assert response.json()[0]["title"] == "title"


# --- Testy blokowania -------------------------------------------------------------
# Blokada = "czarna lista" na festiwalu: opaska (token) dalej wygląda na prawdziwą,
# ale bramkarz sprawdza listę (is_active w bazie) i nie wpuszcza.
# Wzór początku testów: id victora bierzemy z /users/me, bo fixture auth_headers
# zwraca tylko nagłówek z tokenem, a nie id.


def test_admin_blocks_user(client, auth_headers, admin_headers):
    # 1. id victora (auth_headers = jego opaska, bez loginu i hasła).
    response = client.get("/users/me", headers=auth_headers)
    assert response.status_code == 200

    # 2. admin blokuje victora: f"..." wstawia liczbę w miejsce {user_id}.
    user_id = response.json()["id"]
    response = client.post(f"/admin/users/{user_id}/block", headers=admin_headers)
    assert response.status_code == 200
    # `is False`, a nie `== False`: dla wartości logicznych sprawdzamy "to samo".
    assert response.json()["is_active"] is False
    # Test BEZPIECZEŃSTWA: pilnuje sita response_model=UserPublic.
    # `in` na słowniku sprawdza KLUCZE (nazwy pól). Sprawdzone na zepsutej
    # kopii: bez response_model hash wycieka i ten assert pada.
    assert "hashed_password" not in response.json()


def test_blocked_user_old_token_forbidden(client, auth_headers, admin_headers):
    response = client.get("/users/me", headers=auth_headers)
    assert response.status_code == 200

    user_id = response.json()["id"]
    response = client.post(f"/admin/users/{user_id}/block", headers=admin_headers)
    assert response.status_code == 200

    # STARY token victora, wydany PRZED blokadą: dalej prawdziwy i ważny,
    # a mimo to 403. get_current_user przy każdym requeście czyta użytkownika
    # z bazy, więc blokada działa od razu, bez czekania, aż token wygaśnie.
    response = client.get("/notes", headers=auth_headers)
    assert response.status_code == 403


def test_blocked_user_cannot_login(client, auth_headers, admin_headers):
    response = client.get("/users/me", headers=auth_headers)
    assert response.status_code == 200

    user_id = response.json()["id"]
    response = client.post(f"/admin/users/{user_id}/block", headers=admin_headers)
    assert response.status_code == 200

    # Próba zdobycia NOWEGO tokena. /token to "kasa biletowa": tam opaskę się
    # dostaje, więc wysyłamy login i hasło (data= = formularz), a nie headers=.
    # DOBRE hasło: chcemy pokazać, że nawet z nim zablokowany nie wejdzie (403).
    # Ze złym hasłem byłoby 401 i test nic by nie mówił o blokadzie.
    response = client.post("/token", data={"username": "victor", "password": "kot123"})
    assert response.status_code == 403


def test_admin_unblocks_user(client, auth_headers, admin_headers):
    response = client.get("/users/me", headers=auth_headers)
    assert response.status_code == 200

    user_id = response.json()["id"]
    response = client.post(f"/admin/users/{user_id}/block", headers=admin_headers)
    assert response.status_code == 200

    # Odblokowanie: odpowiedź pokazuje is_active znowu na True.
    response = client.post(f"/admin/users/{user_id}/unblock", headers=admin_headers)
    assert response.status_code == 200
    assert response.json()["is_active"] is True

    # Ten sam STARY token znowu działa: token przez cały czas był prawdziwy,
    # zmieniał się tylko wpis w bazie.
    response = client.get("/notes", headers=auth_headers)
    assert response.status_code == 200


def test_cannot_block_admin(client, admin_headers):
    # Jedyny admin w teście próbuje zablokować SAM SIEBIE. Dostaje 403,
    # bo reguła brzmi "nie zmieniamy adminów", a on też jest adminem.
    # W find_target_user jest JEDEN taki `if`, więc wystarczy JEDEN test.
    # Sprawdzone na zepsutej kopii: bez tego `if` ten test pada.
    response = client.get("/users/me", headers=admin_headers)
    assert response.status_code == 200

    user_id = response.json()["id"]
    response = client.post(f"/admin/users/{user_id}/block", headers=admin_headers)
    assert response.status_code == 403


def test_user_cannot_block(client, auth_headers):
    # Zwykły victor ZALOGOWANY (ma token) próbuje użyć zaplecza: 403
    # ("wiem, kim jesteś, ale nie jesteś adminem"). Bez headers= byłoby 401
    # ("nie wiem, kim jesteś") i test sprawdzałby coś innego.
    # Id 1 może nawet nie istnieć: bramkarz AdminUser zatrzymuje wcześniej.
    response = client.post("/admin/users/1/block", headers=auth_headers)
    assert response.status_code == 403


# --- Testy usuwania użytkownika ---------------------------------------------------
# Usunięcie = wymeldowanie z hotelu: znika konto i WSZYSTKIE jego notatki,
# ale tylko jego. Wzór jak przy blokowaniu: id bierzemy z /users/me.
# Przy 204 nie sprawdzamy response.json(): odpowiedź jest pusta.


def test_admin_deletes_user_with_notes(client, auth_headers, admin_headers):
    # 1. id victora.
    response = client.get("/users/me", headers=auth_headers)
    assert response.status_code == 200

    user_id = response.json()["id"]

    # 2. victor ma notatkę, która ma ZNIKNĄĆ razem z nim.
    response = client.post(
        "/notes", json={"title": "title", "content": "content"}, headers=auth_headers
    )
    assert response.status_code == 200

    # 3. admin ma notatkę, która ma PRZETRWAĆ. Bez niej test nie odróżniłby
    #    "usuń notatki victora" od "usuń wszystkie notatki" (brak .where):
    #    oba dałyby pustą listę. Sprawdzone na zepsutej kopii.
    response = client.post(
        "/notes", json={"title": "admin", "content": "zostaje"}, headers=admin_headers
    )
    assert response.status_code == 200

    # 4. usunięcie: metoda DELETE sama mówi "usuń", więc adres bez końcówki.
    response = client.delete(f"/admin/users/{user_id}", headers=admin_headers)
    assert response.status_code == 204

    # 5. został tylko admin.
    response = client.get("/admin/users", headers=admin_headers)
    assert response.status_code == 200

    assert len(response.json()) == 1

    # 6. len == 1: notatka victora zniknęła. [0]["title"]: przetrwała ta admina.
    #    response.json() to LISTA, więc najpierw [0] (pierwsza notatka),
    #    a dopiero potem ["title"].
    response = client.get("/admin/notes", headers=admin_headers)
    assert response.status_code == 200

    assert len(response.json()) == 1
    assert response.json()[0]["title"] == "admin"


def test_deleted_user_old_token(client, auth_headers, admin_headers):
    response = client.get("/users/me", headers=auth_headers)
    assert response.status_code == 200

    user_id = response.json()["id"]

    # Tu MUSI być 204: gdyby admin_headers zabrakło, serwer dałby 401 i nic
    # by nie usunął, a ostatni assert (401) i tak by przeszedł.
    response = client.delete(f"/admin/users/{user_id}", headers=admin_headers)
    assert response.status_code == 204

    # Stary token victora: podpis dobry, ale konta NIE MA w bazie, więc
    # get_current_user "nie wie, kim jesteś" -> 401. (Przy blokadzie konto
    # istniało, dlatego tam było 403: "znam cię, ale nie wolno ci".)
    response = client.get("/notes", headers=auth_headers)
    assert response.status_code == 401


def test_cannot_delete_admin(client, admin_headers):
    # Jak przy blokowaniu: jedyny admin próbuje usunąć SAM SIEBIE -> 403
    # z find_target_user ("nie zmieniamy adminów").
    response = client.get("/users/me", headers=admin_headers)
    assert response.status_code == 200

    user_id = response.json()["id"]

    response = client.delete(f"/admin/users/{user_id}", headers=admin_headers)
    assert response.status_code == 403


def test_delete_missing_user(client, admin_headers):
    # W bazie testowej są tylko konta z fixture'ów, więc id 999 na pewno nie ma
    # -> 404 z find_target_user.
    response = client.delete("/admin/users/999", headers=admin_headers)
    assert response.status_code == 404


# --- Testy notatek w panelu admina --------------------------------------------------
# Każde nowe "drzwi" admina sprawdzamy z dwóch stron:
#   - admin MOŻE (sukces + zmiana naprawdę widoczna u właściciela),
#   - zwykły user NIE może (403),
# plus brakująca notatka (404). Sam test "admin może" nie wykryje, że drzwi
# są otwarte dla wszystkich (np. CurrentUser zamiast AdminUser).


def test_admin_edits_other_users_note(client, auth_headers, admin_headers):
    # 1. victor tworzy notatkę.
    response = client.post(
        "/notes", json={"title": "title", "content": "content"}, headers=auth_headers
    )
    assert response.status_code == 200

    note_id = response.json()["id"]

    # 2. admin poprawia CUDZĄ notatkę przez swoje drzwi /admin/notes.
    response = client.put(
        f"/admin/notes/{note_id}",
        json={"title": "title1", "content": "content"},
        headers=admin_headers,
    )
    assert response.status_code == 200

    # 3. EFEKT u właściciela: victor widzi nowy tytuł. Samo 200 wyżej
    #    nie wystarczy: endpoint mógłby odpowiedzieć 200, a nic nie zapisać.
    response = client.get(f"/notes/{note_id}", headers=auth_headers)
    assert response.status_code == 200

    assert response.json()["title"] == "title1"


def test_admin_deletes_other_users_note(client, auth_headers, admin_headers):
    response = client.post(
        "/notes", json={"title": "title", "content": "content"}, headers=auth_headers
    )
    assert response.status_code == 200

    note_id = response.json()["id"]

    response = client.delete(f"/admin/notes/{note_id}", headers=admin_headers)
    assert response.status_code == 204

    # LISTA /notes, a nie /notes/{note_id}: lista zawsze daje 200 (czasem []),
    # a jedna notatka, której nie ma, dałaby 404. Pusta lista = victorowi
    # naprawdę nic nie zostało.
    response = client.get("/notes", headers=auth_headers)
    assert response.status_code == 200

    assert response.json() == []


def test_admin_note_missing(client, admin_headers):
    # Notatki 999 nie ma -> 404 dla obu akcji. PUT dostaje poprawny json,
    # żeby 404 nie pomyliło się z 422 ("brak danych").
    response = client.put(
        "/admin/notes/999",
        json={"title": "title", "content": "content"},
        headers=admin_headers,
    )
    assert response.status_code == 404

    response = client.delete("/admin/notes/999", headers=admin_headers)
    assert response.status_code == 404


def test_user_cannot_use_admin_notes(client, admin_headers, auth_headers):
    # Czyja notatka - bez znaczenia: AdminUser zatrzymuje victora ZANIM
    # endpoint zajrzy do notatki. (Cudze notatki przez zwykłe /notes
    # sprawdza test_cannot_modify_other_users_note -> 404.)
    response = client.post(
        "/notes", json={"title": "title", "content": "content"}, headers=admin_headers
    )
    assert response.status_code == 200

    note_id = response.json()["id"]

    # 403 = "wiem, kim jesteś, ale to nie dla ciebie" (zwykła opaska
    # przy drzwiach biura organizatora).
    response = client.delete(f"/admin/notes/{note_id}", headers=auth_headers)
    assert response.status_code == 403

    # Poprawny json: bez niego zepsuty kod dałby mylące 422 zamiast 200.
    response = client.put(
        f"/admin/notes/{note_id}",
        json={"title": "x", "content": "y"},
        headers=auth_headers,
    )
    assert response.status_code == 403
