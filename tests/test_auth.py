# test_auth.py - testy kont i logowania: rejestracja, /token, /users/me.
# Fixture'y (client, auth_headers, ...) przychodzą z conftest.py.

from fastapi.testclient import TestClient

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


# --- Testy walidacji hasła -------------------------------------------------------
# Zasady z models.py (UserCreate): 3-25 znaków, najwyżej 3 znaki specjalne.
# Złe hasło odrzuca Pydantic, zanim ruszy kod endpointu -> 422.
# Testujemy obie strony granicy: "o jeden za dużo" ma NIE przejść,
# a "dokładnie na granicy" MA przejść (tu najłatwiej o pomyłkę > vs >=).


def test_password_too_short(client: TestClient):
    response = client.post("/users", json={"username": "victor", "password": "ab"})
    assert response.status_code == 422


def test_password_too_long(client: TestClient):
    response = client.post("/users", json={"username": "victor", "password": "a" * 26})
    assert response.status_code == 422


def test_password_too_many_special(client: TestClient):
    # 4 znaki specjalne: @ # $ !
    response = client.post("/users", json={"username": "victor", "password": "ab@#$!"})
    assert response.status_code == 422


def test_password_limits_ok(client: TestClient):
    # Każde konto z INNĄ nazwą: ta sama nazwa dałaby 409 (zajęta),
    # a my chcemy sprawdzić hasło, nie nazwę.
    # Dokładnie 3 znaki -> OK.
    response = client.post("/users", json={"username": "victor", "password": "abc"})
    assert response.status_code == 201

    # Dokładnie 3 znaki specjalne (# @ !) -> OK.
    response = client.post("/users", json={"username": "victor1", "password": "ab#c@!"})
    assert response.status_code == 201

    # Dokładnie 25 znaków -> OK.
    response = client.post("/users", json={"username": "victor2", "password": "a" * 25})
    assert response.status_code == 201


# --- Testy walidacji nazwy użytkownika -------------------------------------------
# Zasady z models.py (UserCreate): 3-20 znaków, tylko litery, cyfry, _ i -.
# Hasło jest zawsze poprawne: wtedy 422 może oznaczać tylko złą nazwę.


def test_username_too_short(client: TestClient):
    response = client.post("/users", json={"username": "ab", "password": "kot1234"})
    assert response.status_code == 422


def test_username_too_long(client: TestClient):
    response = client.post("/users", json={"username": "a" * 21, "password": "kot1234"})
    assert response.status_code == 422


def test_username_invalid_chars(client: TestClient):
    response = client.post("/users", json={"username": "a b", "password": "kot1234"})
    assert response.status_code == 422

    response = client.post("/users", json={"username": "a!b", "password": "kot1234"})
    assert response.status_code == 422


def test_username_limits_ok(client: TestClient):
    response = client.post("/users", json={"username": "a" * 20, "password": "kot1234"})
    assert response.status_code == 201

    response = client.post("/users", json={"username": "abc", "password": "kot1234"})
    assert response.status_code == 201

    response = client.post("/users", json={"username": "a_b-c", "password": "kot1234"})
    assert response.status_code == 201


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
