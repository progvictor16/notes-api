# database.py - połączenie z bazą danych SQLite.
# SQLite to cała baza w jednym pliku (tu notes.db), bez osobnego serwera.
# Plik notes.db jest w .gitignore: to dane, a nie kod, więc nie trafia do repo.

from pathlib import Path

from sqlmodel import Session, SQLModel, create_engine

# Baza leży w głównym folderze projektu (piętro wyżej niż backend/).
# Pełna ścieżka zamiast samego "notes.db": inaczej uruchomienie serwera
# z innego folderu utworzyłoby tam drugą, pustą bazę.
sqlite_file = Path(__file__).parent.parent / "notes.db"
# Adres bazy: "sqlite:///" + ścieżka do pliku.
sqlite_url = f"sqlite:///{sqlite_file}"

# SQLite domyślnie pozwala używać połączenia tylko w wątku, który je otworzył.
# FastAPI obsługuje requesty w różnych wątkach, więc wyłączamy to sprawdzanie.
connect_args = {"check_same_thread": False}

# Engine = "fabryka połączeń" z bazą. Tworzony RAZ na całą aplikację.
engine = create_engine(sqlite_url, connect_args=connect_args)


# Tworzy plik bazy i wszystkie tabele z modeli z table=True (u nas: note).
# Jeśli tabela już istnieje, nic nie robi (dane zostają).
def create_db_and_tables():
    SQLModel.metadata.create_all(engine)


# Daje JEDNĄ sesję na jeden request (sesja = "rozmowa" z bazą).
# yield zamiast return: FastAPI bierze sesję, uruchamia endpoint, a po jego
# zakończeniu wraca tutaj i kończy blok `with`, który zamyka sesję.
# Dzięki temu każdy request ma świeżą sesję i nic nie zostaje otwarte.
def get_session():
    with Session(engine) as session:
        yield session
