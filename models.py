# models.py - opis danych: jak wygląda notatka.
# SQLModel łączy dwie rzeczy w jednym: Pydantic (sprawdzanie danych z requestu)
# i SQLAlchemy (tabele w bazie danych).

from sqlmodel import Field, SQLModel


# Model WEJŚCIOWY: to, co klient wysyła w POST i PUT.
# Nie ma id, bo id nadaje baza, a nie klient.
# FastAPI sprawdza nim body requestu: brak pola albo zły typ -> odpowiedź 422.
class NoteCreate(SQLModel):
    title: str
    content: str


# Model TABELI: to, co jest zapisane w bazie.
# Dziedziczy po NoteCreate, więc ma title i content, a dokłada do nich id.
# table=True = "zrób z tego tabelę w bazie" (tabela "note").
# table=True NIE dziedziczy się dalej, dlatego NoteCreate tabelą nie jest.
class Note(NoteCreate, table=True):
    # int | None = None: przed zapisem notatka nie ma jeszcze id (None),
    # po session.commit() baza nadaje kolejny numer.
    # primary_key=True = klucz główny: unikalny numer wiersza, po nim szuka session.get.
    id: int | None = Field(default=None, primary_key=True)
