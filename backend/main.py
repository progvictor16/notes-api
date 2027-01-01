# main.py - punkt startowy: SKŁADA aplikację z gotowych części.
# Uruchamianie (z głównego folderu projektu): fastapi dev backend/main.py
#   ->  dokumentacja w przeglądarce: /docs
#
# Sam prawie nie ma endpointów. Robi tylko rzeczy wspólne dla całej aplikacji:
# logi, middleware, start bazy, frontend, /health i podpięcie routerów:
#   auth.py         -> /users, /users/me, /token
#   notes.py        -> /notes...
#   dependencies.py -> wspólne zależności (sesja bazy, zalogowany użytkownik)

# --- Importy -----------------------------------------------------------------
# Kolejność (pilnuje jej Ruff): 1) biblioteka standardowa Pythona,
# 2) zainstalowane pakiety (pip), 3) nasze własne pliki. Grupy oddziela pusta linia.
import logging  # logi: "dziennik" aplikacji z czasem i poziomem ważności
import time  # stoper do mierzenia, ile trwa request
from pathlib import Path  # ścieżki do plików niezależne od systemu

from fastapi import FastAPI, Request
from fastapi.staticfiles import StaticFiles

from admin import router as admin_router
from auth import router as auth_router
from database import create_db_and_tables
from notes import router as notes_router

# --- Logi --------------------------------------------------------------------
# basicConfig ustawia logi RAZ dla całego programu (także dla auth.py i notes.py):
# - level=INFO: pokazuj INFO, WARNING, ERROR (ukryj szczegółowe DEBUG)
# - format: jak wygląda linijka, np. "2026-12-03 13:51:05 WARNING notes: ..."
logging.basicConfig(
    level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
)

# Logger tego pliku. __name__ to nazwa modułu ("main"), więc w logach widać,
# z którego pliku przyszła wiadomość.
logger = logging.getLogger(__name__)

# Obiekt aplikacji. Routery, middleware i frontend "przyczepiają się" do niego.
app = FastAPI()

# Podpięcie routerów: endpointy z auth.py, notes.py i admin.py stają się częścią app.
# `as auth_router` w imporcie = nadajemy inną nazwę, bo każdy plik ma `router`.
app.include_router(auth_router)
app.include_router(notes_router)
app.include_router(admin_router)

# Frontend (folder frontend/: HTML, CSS, JS) serwowany pod adresem /app.
# Ten sam adres co API = przeglądarka nie blokuje requestów (brak problemu CORS).
# html=True: wejście na /app/ zwraca frontend/index.html.
# Path(__file__) = ten plik, .parent = backend/, .parent.parent = główny folder
# projektu, a w nim leży frontend/ (działa z każdego miejsca).
FRONTEND_DIR = Path(__file__).parent.parent / "frontend"
app.mount("/app", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")


# --- Middleware ----------------------------------------------------------------
# Middleware to "ochroniarz na wejściu": przechodzi przez niego KAŻDY request,
# zanim trafi do endpointu i zaraz po tym, jak endpoint odpowie.
# Tu używamy go do zalogowania każdego requestu razem z czasem trwania.
@app.middleware("http")
async def log_requests(request: Request, call_next):
    # Start stopera (w sekundach). perf_counter jest dokładny do pomiaru czasu.
    start_time = time.perf_counter()

    # call_next przekazuje request dalej, do właściwego endpointu.
    # await = poczekaj, aż endpoint skończy. W `response` jest gotowa odpowiedź.
    response = await call_next(request)

    # Ile minęło: (teraz - start) w sekundach, * 1000 = milisekundy.
    # Nazwa NIE może być `time`, bo zasłoniłaby moduł time (UnboundLocalError).
    time_ms = (time.perf_counter() - start_time) * 1000

    # Szablon + wartości: każdy znacznik dostaje kolejną wartość po przecinku.
    # %s = wstaw jako tekst, %.1f = liczba z 1 miejscem po przecinku.
    # Wynik np.: "GET /notes 200 2.4ms"
    logger.info(
        "%s %s %s %.1fms",
        request.method,  # GET / POST / PUT / DELETE
        request.url.path,  # np. /notes/5
        response.status_code,  # kod z ODPOWIEDZI (request go jeszcze nie zna)
        time_ms,
    )

    # Bez tego przeglądarka nie dostałaby żadnej odpowiedzi.
    return response


# --- Start aplikacji ----------------------------------------------------------------
# Uruchamia się raz, przy starcie serwera: tworzy plik bazy i tabele, jeśli ich nie ma.
# (on_event jest "deprecated", czyli przestarzałe; nowszy sposób to lifespan.
# Działa, stąd tylko ostrzeżenie DeprecationWarning w testach.)
# Uwaga: TestClient bez `with` NIE odpala startupu, dlatego testy tworzą tabele same.
@app.on_event("startup")
def on_startup():
    create_db_and_tables()


# Prosty endpoint "czy serwer żyje?" - używany np. przez monitoring i hosting w chmurze.
# Zostaje w main.py, bo dotyczy całej aplikacji, a nie notatek ani kont.
@app.get("/health")
def health_check():
    return {"status": "ok"}
