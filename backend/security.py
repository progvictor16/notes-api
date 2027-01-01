# security.py - bezpieczeństwo: hashowanie i sprawdzanie haseł.
# Hasła NIGDY nie zapisujemy w bazie tak, jak wpisał je użytkownik.
# Gdyby ktoś wykradł notes.db, miałby hasła wszystkich (a ludzie używają
# tych samych haseł do maila czy banku). Zapisujemy tylko HASH.
#
# Hash = "odcisk palca" hasła: z hasła da się zrobić hash, ale z hasha
# NIE da się odtworzyć hasła (działa w jedną stronę, w przeciwieństwie
# do szyfrowania, które da się odwrócić kluczem).
#
# Druga część pliku: tokeny JWT do logowania (krok 15b).

import os
from datetime import datetime, timedelta, timezone

import jwt
from pwdlib import PasswordHash

# Obiekt do hashowania z zalecanymi ustawieniami (algorytm argon2).
# Tworzymy go raz i używamy w obu funkcjach poniżej.
password_hash = PasswordHash.recommended()

# --- Ustawienia tokenów JWT ------------------------------------------------------
# Nazwy WIELKIMI literami = STAŁE (konwencja): wartości, których program nie zmienia.
#
# SECRET_KEY: tajny klucz do PODPISYWANIA tokenów. Zna go tylko serwer.
# Kto go zna, może wystawić token dla dowolnego użytkownika, dlatego
# prawdziwy klucz NIGDY nie trafia do repo.
# os.getenv("SECRET_KEY", domyślna) = weź klucz ze zmiennej środowiskowej
# (na serwerze ustawia się ją poza kodem), a jeśli jej nie ma, użyj
# wartości domyślnej. Ta domyślna nadaje się tylko do nauki na własnym komputerze.
SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-secret-key-change-me-in-production")
# HS256 = sposób liczenia podpisu (HMAC + SHA-256), ten sam klucz podpisuje i sprawdza.
ALGORITHM = "HS256"
# Po ilu minutach token przestaje działać (trzeba zalogować się ponownie).
# Krótki czas = mniejsza szkoda, gdyby ktoś ukradł token.
ACCESS_TOKEN_EXPIRE_MINUTES = 30


# Zamienia hasło na hash, np. "kot123" -> "$argon2id$v=19$m=65536,...".
# Używane przy REJESTRACJI: do bazy trafia wynik tej funkcji.
# Ten sam "kot123" za każdym razem daje INNY hash, bo argon2 dokleja
# losową "sól" (fragment po "p=4$"). Dzięki temu dwie osoby z tym samym
# hasłem mają w bazie różne hashe.
def hash_password(password: str) -> str:
    return password_hash.hash(password)


# Sprawdza, czy wpisane hasło pasuje do hasha z bazy. Zwraca True albo False.
# Używane przy LOGOWANIU (krok 15b).
# Nie porównujemy przez == i nie hashujemy hasła jeszcze raz (przez sól
# wyszedłby inny hash). verify wyciąga sól z hashed_password, hashuje nią
# wpisane hasło i dopiero wtedy porównuje.
# Uwaga: hashed_password to hash Z BAZY, nie wolno go nadpisywać.
def verify_password(password: str, hashed_password: str) -> bool:
    return password_hash.verify(password, hashed_password)


# Tworzy token JWT ("opaskę na festiwalu") dla zalogowanego użytkownika.
# Używane przy LOGOWANIU (POST /token), po sprawdzeniu hasła.
# Token = 3 części oddzielone kropkami: nagłówek.treść.podpis
#   treść (payload) = słownik poniżej, zakodowany, ale NIE zaszyfrowany:
#     każdy może go odczytać, więc nigdy nie wkładamy tam hasła.
#   podpis = liczony z treści i SECRET_KEY. Zmiana treści (np. "victor"
#     na "admin") psuje podpis i serwer odrzuca token.
def create_access_token(username: str) -> str:
    # Teraz (w strefie UTC, żeby nie było problemów ze strefami czasowymi)
    # + 30 minut = moment, w którym token wygasa.
    expire = datetime.now(timezone.utc) + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    # "sub" (subject) = kogo dotyczy token, "exp" (expiration) = do kiedy ważny.
    # To standardowe nazwy z JWT: biblioteka sama sprawdza "exp" przy odczycie.
    payload = {"sub": username, "exp": expire}
    # encode = zakoduj treść i dołóż podpis. Wynik to tekst "eyJ...".
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


# Odwrotność create_access_token: "czytnik opasek przy bramce".
# Dostaje token z requestu, zwraca nazwę użytkownika albo None, gdy tokenowi
# nie można ufać. Ten plik nie wie nic o HTTP: zamianę None na 401 robi main.py.
def decode_access_token(token: str) -> str | None:
    try:
        # decode SAM sprawdza podpis (czy nikt nie zmienił treści) i "exp"
        # (czy nie minęło 30 minut). Gdy coś jest nie tak, rzuca wyjątek.
        # algorithms=[ALGORITHM]: akceptujemy TYLKO HS256, cokolwiek twierdzi
        # nagłówek tokenu (chroni przed tokenem z "alg": "none").
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        # .get zamiast ["sub"]: brak "sub" da None zamiast KeyError.
        return payload.get("sub")
    # InvalidTokenError to "rodzic" wszystkich błędów tokenu: łapie naraz
    # podróbkę (InvalidSignatureError), wygasły token (ExpiredSignatureError)
    # i śmieci (DecodeError). Zły token to normalna sytuacja, nie awaria,
    # więc zamiast błędu 500 spokojnie zwracamy None.
    except jwt.InvalidTokenError:
        return None
