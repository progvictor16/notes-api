# make_admin.py - nadaje rolę admina istniejącemu użytkownikowi.
# Użycie (z folderu projektu):  python backend/make_admin.py admin
#
# Dlaczego skrypt, a nie endpoint? Problem jajka i kury: adminem może zrobić
# tylko admin, a na początku żadnego nie ma. Skrypt zmienia rolę PROSTO W BAZIE,
# z pominięciem API, więc uruchomi go tylko ktoś z dostępem do serwera
# i pliku notes.db (właściciel aplikacji), a nie przypadkowy użytkownik.
# Nazwa konta "admin" niczego nie daje: uprawnienia daje dopiero pole role.

import sys

from sqlmodel import Session, select

from database import engine
from models import User

# sys.argv = lista słów wpisanych w terminalu, np. dla "python backend/make_admin.py admin":
#   ["backend/make_admin.py", "admin"]  ->  [0] to nazwa skryptu, [1] to nazwa użytkownika.
# Inna liczba słów = ktoś pomylił komendę: pokazujemy, jak jej użyć.
# sys.exit(1) kończy skrypt z kodem błędu (0 = sukces, coś innego = błąd).
if len(sys.argv) != 2:
    print("Użycie: python backend/make_admin.py <username>")
    sys.exit(1)
username = sys.argv[1]

# Ta sama baza (engine z database.py) co serwer. Zmiana jest widoczna od razu:
# serwer przy KAŻDYM requeście czyta rolę z bazy, więc nie trzeba się
# logować od nowa (roli nie ma w tokenie, jest tylko nazwa użytkownika).
with Session(engine) as session:
    # User.username (KLASA) = kolumna w zapytaniu, username = tekst z terminala.
    user = session.exec(select(User).where(User.username == username)).first()
    if not user:
        print(f"Nie ma użytkownika {username}")
        sys.exit(1)
    # Jak w modify_note: zmieniamy pole istniejącego obiektu, potem add + commit.
    user.role = "admin"
    session.add(user)
    session.commit()
    print(f"{username} jest teraz adminem")
