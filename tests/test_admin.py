# test_admin.py - testy panelu admina: podgląd, blokowanie, usuwanie kont
# i moderacja notatek. Fixture'y (client, auth_headers, admin_headers, ...)
# przychodzą z conftest.py.

from fastapi.testclient import TestClient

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
