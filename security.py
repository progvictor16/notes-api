# security.py - bezpieczeństwo: hashowanie i sprawdzanie haseł.
# Hasła NIGDY nie zapisujemy w bazie tak, jak wpisał je użytkownik.
# Gdyby ktoś wykradł notes.db, miałby hasła wszystkich (a ludzie używają
# tych samych haseł do maila czy banku). Zapisujemy tylko HASH.
#
# Hash = "odcisk palca" hasła: z hasła da się zrobić hash, ale z hasha
# NIE da się odtworzyć hasła (działa w jedną stronę, w przeciwieństwie
# do szyfrowania, które da się odwrócić kluczem).

from pwdlib import PasswordHash

# Obiekt do hashowania z zalecanymi ustawieniami (algorytm argon2).
# Tworzymy go raz i używamy w obu funkcjach poniżej.
password_hash = PasswordHash.recommended()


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
