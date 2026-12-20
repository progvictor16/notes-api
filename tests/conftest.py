# conftest.py - wspólne fixture'y dla WSZYSTKICH plików testów w tym folderze.
# pytest sam wczytuje conftest.py przed testami, więc fixture'y stąd
# (engine, session, client, auth_headers, admin_headers) działają w każdym
# test_*.py bez żadnego importu. Jak wspólna szatnia dla całego festiwalu,
# zamiast osobnej przy każdej scenie.
#
# Uruchamianie (z głównego folderu projektu): python -m pytest
# pytest.ini mówi pytestowi, gdzie szukać testów (tests/) i kodu aplikacji (.).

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
# Trzy fixture:
#   engine  -> baza w pamięci (jedna na test)
#   session -> sesja dla TESTU, żeby mógł zmienić coś prosto w bazie
#              (np. admin_headers nadaje rolę admina z pominięciem API)
#   client  -> "przeglądarka"; KAŻDY request dostaje własną, świeżą sesję
@pytest.fixture(name="engine")
def engine_fixture():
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
    yield engine
    # po teście: zamknij połączenie, baza w pamięci znika
    engine.dispose()


@pytest.fixture(name="session")
def session_fixture(engine):
    # Kod PRZED yield = przygotowanie, yield = tu działa test,
    # po teście blok `with` się kończy i zamyka sesję.
    with Session(engine) as session:
        yield session


@pytest.fixture(name="client")
def client_fixture(engine):
    # 3. podmień get_session: zamiast prawdziwego notes.db baza w pamięci.
    # dependency_overrides = "zamiast tej zależności użyj tej" (dubler aktora).
    #
    # Nowa sesja na KAŻDY request, tak jak w prawdziwej aplikacji
    # (database.get_session). Po co? Sesja zamykana bez commit cofa zmiany.
    # Gdyby endpoint zapomniał o session.commit(), następny request
    # (z nową sesją) nie zobaczy zmian i test to wykryje. Przy jednej
    # wspólnej sesji na cały test taki błąd przechodził niezauważony.
    def get_session_override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = get_session_override
    # 4. daj testowi klienta
    # TestClient udaje przeglądarkę: wysyła requesty do app
    # bez uruchamiania serwera.
    yield TestClient(app)
    # 5. po teście: cofnij podmianę
    # `app` jest jeden na wszystkie testy, a ta baza zaraz zniknie.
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

    # session i client korzystają z TEJ SAMEJ bazy w pamięci (wspólny engine).
    # Po commit zmiana roli jest zapisana, więc kolejne requesty ją zobaczą.
    user = session.exec(select(User).where(User.username == "admin")).first()
    user.role = "admin"
    session.add(user)
    session.commit()

    response = client.post("/token", data={"username": "admin", "password": "admin"})
    assert response.status_code == 200

    token = response.json()["access_token"]

    return {"Authorization": f"Bearer {token}"}
