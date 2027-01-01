# models.py - opis danych: jak wygląda notatka.
# SQLModel łączy dwie rzeczy w jednym: Pydantic (sprawdzanie danych z requestu)
# i SQLAlchemy (tabele w bazie danych).

from pydantic import field_validator
from sqlmodel import Field, SQLModel


# Model WEJŚCIOWY: to, co klient wysyła w POST i PUT.
# Nie ma id, bo id nadaje baza, a nie klient.
# FastAPI sprawdza nim body requestu: brak pola albo zły typ -> odpowiedź 422.
# Limity długości działają we WSZYSTKICH endpointach, które przyjmują
# NoteCreate: POST /notes, PUT /notes/{id} i PUT /admin/notes/{id}.
# Za długi albo pusty tekst -> 422, zanim ruszy kod endpointu.
# Uwaga: "   " (same spacje) to dla Pydantica 3 znaki, więc przechodzi.
class NoteCreate(SQLModel):
    title: str = Field(min_length=1, max_length=25)
    content: str = Field(min_length=1, max_length=100)


# Model TABELI: to, co jest zapisane w bazie.
# Dziedziczy po NoteCreate, więc ma title i content, a dokłada do nich id.
# table=True = "zrób z tego tabelę w bazie" (tabela "note").
# table=True NIE dziedziczy się dalej, dlatego NoteCreate tabelą nie jest.
class Note(NoteCreate, table=True):
    # int | None = None: przed zapisem notatka nie ma jeszcze id (None),
    # po session.commit() baza nadaje kolejny numer.
    # primary_key=True = klucz główny: unikalny numer wiersza, po nim szuka session.get.
    id: int | None = Field(default=None, primary_key=True)
    # Właściciel notatki: id użytkownika z tabeli "user".
    # foreign_key="user.id" = klucz obcy: baza wie, że ta liczba wskazuje
    # na wiersz w tabeli user (jak numer klienta na paragonie).
    # Nie ma go w NoteCreate, więc klient NIE może go wysłać: ustawia go
    # endpoint na podstawie tokenu.
    user_id: int | None = Field(default=None, foreign_key="user.id")


# --- Użytkownicy ---------------------------------------------------------------
# Trzy modele, bo dane użytkownika wyglądają inaczej w każdym miejscu:
#   UserCreate - co klient WYSYŁA (ze zwykłym hasłem)
#   User       - co jest w BAZIE (z hashem zamiast hasła)
#   UserPublic - co API ZWRACA (bez hasła i bez hasha)


# Model WEJŚCIOWY rejestracji (POST /users).
# Tu hasło jest jeszcze zwykłym tekstem. Endpoint od razu zamienia je na hash
# i samo hasło nigdzie nie jest zapisywane.
# Zasady nazwy i hasła sprawdzamy TYLKO tu, przy rejestracji: logowanie (/token) ich
# nie zna, więc stare konta z "niezgodnymi" danymi dalej mogą się zalogować.
class UserCreate(SQLModel):
    username: str = Field(min_length=3, max_length=20)
    # Długość: gotowe opcje Pydantica. Za krótkie/za długie -> 422.
    password: str = Field(min_length=3, max_length=25)

    # Nazwa: tylko litery (też polskie), cyfry, _ i -.
    # Sprawdzamy listę DOZWOLONYCH znaków, a nie zakazanych: zakazanych
    # są tysiące i zawsze jakiś by się przemknął.
    @field_validator("username")
    @classmethod
    def check_username(cls, username: str) -> str:
        for char in username:
            if not char.isalnum() and char not in "_-":
                raise ValueError("Username can only contain letters, digits, _ and -")
        return username

    # Własna zasada, której Pydantic nie ma: najwyżej 3 znaki specjalne.
    # @field_validator("password") = "uruchom tę funkcję przy sprawdzaniu
    # pola password". Bez dekoratora funkcja nigdy by się nie wykonała.
    # raise ValueError -> Pydantic zamienia to na 422 z naszym komunikatem.
    # return password -> MUSI być: to, co zwrócimy, trafia do pola.
    @field_validator("password")
    @classmethod
    def check_special_chars(cls, password: str) -> str:
        # Znak specjalny = wszystko, co NIE jest literą ani cyfrą
        # (też spacja; polskie litery jak "ż" to litery).
        special = 0
        for char in password:
            if not char.isalnum():
                special += 1
        if special > 3:
            raise ValueError("Password can have at most 3 special characters")
        return password


# Model TABELI użytkowników (tabela "user").
# NIE dziedziczy po UserCreate: wtedy odziedziczyłby pole password
# i zwykłe hasło trafiłoby do bazy. Zamiast niego jest hashed_password.
# Tak jak Note musi dziedziczyć po SQLModel i mieć table=True.
# username ma być unikalne (Field(unique=True)): baza nie pozwoli na dwóch
# użytkowników o tej samej nazwie. index=True przyspiesza szukanie po nazwie
# (jak spis treści w książce), a po nazwie będziemy szukać przy logowaniu.
class User(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    username: str = Field(unique=True, index=True)
    hashed_password: str
    # Rola: "user" (zwykły) albo "admin". Każde nowe konto dostaje "user".
    # NIE ma jej w UserCreate, więc nikt nie wyśle przy rejestracji
    # "role": "admin". Admina robi się tylko skryptem make_admin.py.
    # Rola jest w BAZIE, nie w tokenie: zmiana działa od następnego requestu.
    role: str = Field(default="user")
    is_active: bool = Field(default=True)


# Model ODPOWIEDZI: to, co API pokazuje na zewnątrz.
# Używany jako response_model=UserPublic w endpoincie: FastAPI przepuści
# w odpowiedzi tylko te pola, więc hash nigdy nie wycieknie, nawet gdy
# endpoint zwróci cały obiekt User.
# id: int (bez None), bo zwracamy tylko użytkowników już zapisanych w bazie.
class UserPublic(SQLModel):
    id: int
    username: str
    role: str  # widoczna w /users/me: frontend wie, czy pokazać panel admina
    is_active: bool


# Model ODPOWIEDZI logowania (POST /token).
# Bez table=True, bo tokenów nie zapisujemy w bazie: serwer nie musi ich
# pamiętać, wystarczy, że umie sprawdzić podpis.
# Nazwy pól access_token i token_type wymaga standard OAuth2. Dzięki nim
# przycisk "Authorize" w /docs wie, skąd wziąć token.
class Token(SQLModel):
    access_token: str  # sam token JWT, "eyJ..."
    token_type: str  # zawsze "bearer" = "kto ma token, ten ma dostęp"
