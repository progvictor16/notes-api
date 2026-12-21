# test_notes.py - testy notatek: CRUD (tworzenie, odczyt, zmiana, usuwanie)
# i to, że każdy widzi i zmienia TYLKO swoje notatki.
# Fixture'y (client, auth_headers, ...) przychodzą z conftest.py.

from fastapi.testclient import TestClient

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

    # EFEKT w bazie: osobny GET, a nie tylko odpowiedź z PUT.
    response = client.get(f"/notes/{note_id}", headers=auth_headers)
    assert response.status_code == 200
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


# --- Testy limitów notatki -------------------------------------------------------
# Limity z models.py (NoteCreate): tytuł 1-25 znaków, treść 1-100.
# Do granic zawsze "a" * N: jedna litera = dokładnie N znaków.
# ("tresc" * 100 to 500 znaków, taki test nie pilnowałby granicy 100.)


def test_note_title_too_long(client: TestClient, auth_headers: dict):
    response = client.post(
        "/notes", json={"title": "a" * 26, "content": "tresc"}, headers=auth_headers
    )
    assert response.status_code == 422


def test_note_content_too_long(client: TestClient, auth_headers: dict):
    response = client.post(
        "/notes", json={"title": "a", "content": "a" * 101}, headers=auth_headers
    )
    assert response.status_code == 422


def test_note_empty(client: TestClient, auth_headers: dict):
    response = client.post(
        "/notes", json={"title": "", "content": "tresc"}, headers=auth_headers
    )
    assert response.status_code == 422

    response = client.post(
        "/notes", json={"title": "a", "content": ""}, headers=auth_headers
    )
    assert response.status_code == 422


def test_note_limits_ok(client: TestClient, auth_headers: dict):
    response = client.post(
        "/notes",
        json={"title": "a" * 25, "content": "a" * 100},
        headers=auth_headers,
    )
    assert response.status_code == 200


def test_update_note_too_long(client: TestClient, auth_headers: dict):
    response = client.post(
        "/notes",
        json={"title": "a" * 25, "content": "a" * 100},
        headers=auth_headers,
    )
    assert response.status_code == 200

    note_id = response.json()["id"]

    response = client.put(
        f"/notes/{note_id}",
        json={"title": "a" * 26, "content": "a" * 100},
        headers=auth_headers,
    )
    assert response.status_code == 422

    # Samo 422 to odpowiedź API. GET sprawdza, czy w bazie naprawdę
    # został stary tytuł (czyli że odrzucony PUT niczego nie zapisał).
    response = client.get(f"/notes/{note_id}", headers=auth_headers)
    assert response.status_code == 200
    assert response.json()["title"] == "a" * 25
