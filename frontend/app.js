// Frontend do notes-api: czysty JavaScript, bez bibliotek i bez budowania.
// Serwowany przez FastAPI pod /app, więc API jest pod tym samym adresem
// (dzięki temu przeglądarka nie blokuje requestów przez CORS).

const API = window.location.origin;
const TOKEN_KEY = "notes_token";

const $ = (sel) => document.querySelector(sel);

const state = {
  token: localStorage.getItem(TOKEN_KEY),
  notes: [],
  mode: "login", // "login" albo "register"
  editingId: null,
  editingAsAdmin: false, // true = zapis przez PUT /admin/notes/{id}
  me: null, // zalogowany użytkownik z GET /users/me (id, username, role, is_active)
  view: "notes", // "notes" albo "admin"
  users: [], // panel admina: GET /admin/users
  allNotes: [], // panel admina: GET /admin/notes
  ownerFilter: "", // panel admina: id właściciela jako tekst, "" = wszyscy
};

// ---------- Komunikacja z API ----------

// Wspólna funkcja do wszystkich requestów. Jeśli mamy token, dokleja
// nagłówek "Authorization: Bearer <token>" (przyda się od kroku 15c).
async function api(path, { method = "GET", json, form } = {}) {
  const headers = {};
  let body;
  if (json !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(json);
  } else if (form !== undefined) {
    body = new URLSearchParams(form); // formularz, jak wymaga OAuth2 na /token
  }
  if (state.token) headers["Authorization"] = `Bearer ${state.token}`;

  const res = await fetch(API + path, { method, headers, body });
  const data = res.status === 204 ? null : await res.json().catch(() => null);

  if (!res.ok) {
    const message = errorMessage(data, res.status);
    const error = new Error(message);
    error.status = res.status; // np. 422, żeby wywołujący mógł zareagować
    // Przy 422 API podaje też pole: loc = ["body", "username"] -> "username".
    if (Array.isArray(data?.detail)) error.field = data.detail[0]?.loc?.at(-1);
    if (path !== "/token") {
      // 401 = token zły albo konto usunięte, 403 "User is blocked" = blokada
      // (działa od razu, bo API przy każdym requeście czyta konto z bazy).
      const blocked = res.status === 403 && message === "User is blocked";
      if (res.status === 401 || blocked) {
        // handled: logout już pokazał komunikat, showError go nie powtórzy.
        error.handled = true;
        if (state.token) {
          // Zamiast znikającego dymka: wyraźna ramka na ekranie logowania.
          const who = tokenPayload()?.sub;
          logout(blocked ? NOTICES.blocked(who) : NOTICES.expired());
        }
      }
    }
    throw error;
  }
  return data;
}

// FastAPI zwraca błędy jako {"detail": "..."} albo (422) listę błędów walidacji.
function errorMessage(data, status) {
  const detail = data && data.detail;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) return detail.map((d) => d.msg).join(", ");
  return `Błąd ${status}`;
}

// ---------- Token JWT ----------

// Treść tokenu to zwykły JSON zakodowany w base64url, więc odczytamy go
// bez klucza. Podpisu nie sprawdzamy tutaj: to robi serwer.
function decodePart(part) {
  const base64 = part.replace(/-/g, "+").replace(/_/g, "/");
  const json = decodeURIComponent(
    atob(base64)
      .split("")
      .map((c) => "%" + c.charCodeAt(0).toString(16).padStart(2, "0"))
      .join("")
  );
  return JSON.parse(json);
}

function tokenPayload() {
  try {
    return decodePart(state.token.split(".")[1]);
  } catch {
    return null;
  }
}

function minutesLeft() {
  const p = tokenPayload();
  if (!p || !p.exp) return 0;
  return Math.floor((p.exp * 1000 - Date.now()) / 60000);
}

// ---------- Logowanie / rejestracja ----------

function setMode(mode) {
  // Zmiana zakładki (logowanie <-> rejestracja) = czysty formularz.
  // Klik w już aktywną zakładkę niczego nie kasuje.
  if (mode !== state.mode) $("#auth-form").reset();
  state.mode = mode;
  document.querySelectorAll(".tab").forEach((t) =>
    t.classList.toggle("active", t.dataset.tab === mode)
  );
  $("#auth-submit").textContent = mode === "login" ? "Zaloguj się" : "Załóż konto";
  $("#auth-form").password.autocomplete =
    mode === "login" ? "current-password" : "new-password";
  // Wymagania nazwy i hasła pokazujemy tylko przy rejestracji: przy logowaniu stare
  // konta mogą mieć hasło sprzed tych zasad i dalej muszą móc wejść.
  $("#pw-rules").classList.toggle("hidden", mode !== "register");
  $("#name-rules").classList.toggle("hidden", mode !== "register");
  renderAuthRules();
  hideAuthNotice();
}

// ---------- Wymagania nazwy i hasła (rejestracja) ----------
// Te same zasady co w models.py (UserCreate). Frontend sprawdza je tylko
// dla WYGODY (podpowiedź na żywo, bez czekania na serwer). Prawdziwa
// kontrola jest w API: ominięcie frontendu i tak skończy się 422.
const USERNAME_RULES = { min: 3, max: 20 };
const PASSWORD_RULES = { min: 3, max: 25, maxSpecial: 3 };

function passwordCheck(password) {
  // [...password] dzieli na znaki tak jak Python (emoji = 1 znak, a nie 2).
  const chars = [...password];
  // Znak specjalny = nie litera (\p{L}, też "ż") i nie cyfra (\p{N}),
  // czyli to samo co `not char.isalnum()` w Pythonie.
  const special = chars.filter((c) => !/[\p{L}\p{N}]/u.test(c)).length;
  return {
    length: chars.length,
    special,
    lengthOk: chars.length >= PASSWORD_RULES.min && chars.length <= PASSWORD_RULES.max,
    specialOk: special <= PASSWORD_RULES.maxSpecial,
  };
}

// Odhacza zasady na liście pod polem: szare (puste pole), zielone, czerwone.
// Zwraca true, gdy wszystkie zasady są spełnione.
function renderRuleList(listId, value, rules) {
  for (const [name, rule] of Object.entries(rules)) {
    const li = document.querySelector(`#${listId} [data-rule="${name}"]`);
    const status = value === "" ? "idle" : rule.ok ? "ok" : "bad";
    li.className = status;
    li.querySelector(".rule-icon").replaceChildren(
      icon({ idle: "circle", ok: "check", bad: "x" }[status])
    );
    li.querySelector(".rule-text").textContent = rule.text;
    li.querySelector(".rule-count").textContent = value === "" ? "" : rule.count || "";
    li.title = rule.hint || "";
  }
  return Object.values(rules).every((rule) => rule.ok);
}

function renderUsernameRules() {
  // trim(), bo handleAuth wysyła nazwę bez spacji na początku i końcu.
  const username = $("#auth-form").username.value.trim();
  const chars = [...username];
  return renderRuleList("name-rules", username, {
    length: {
      ok: chars.length >= USERNAME_RULES.min && chars.length <= USERNAME_RULES.max,
      text: `${USERNAME_RULES.min}–${USERNAME_RULES.max} znaków`,
      count: `${chars.length}/${USERNAME_RULES.max}`,
    },
    chars: {
      ok: chars.every((c) => /[\p{L}\p{N}_-]/u.test(c)),
      text: "Tylko litery, cyfry, _ i - (bez spacji)",
    },
  });
}

function renderPasswordRules() {
  const password = $("#auth-form").password.value;
  const check = passwordCheck(password);
  return renderRuleList("pw-rules", password, {
    length: {
      ok: check.lengthOk,
      text: `${PASSWORD_RULES.min}–${PASSWORD_RULES.max} znaków`,
      // Licznik jak w polach z limitem znaków, np. "6/25".
      count: `${check.length}/${PASSWORD_RULES.max}`,
    },
    special: {
      ok: check.specialOk,
      text: `Maksymalnie ${PASSWORD_RULES.maxSpecial} znaki specjalne (np. ! @ #)`,
      hint: "Znak specjalny to wszystko poza literą i cyfrą, także spacja.",
    },
  });
}

function renderAuthRules() {
  renderUsernameRules();
  renderPasswordRules();
}

// ---------- Komunikaty na ekranie logowania ----------
// Jedna ramka nad formularzem zamiast czerwonego tekstu po angielsku.
// API zwraca krótkie "detail" po angielsku (to dobre dla programistów),
// a tu zamieniamy je na zrozumiały polski komunikat dla użytkownika.
// kind: "danger" (czerwona), "warning" (pomarańczowa), "info" (fioletowa).
const NOTICES = {
  blocked: (name) => ({
    kind: "danger",
    icon: "ban",
    title: name ? `Konto „${name}” jest zablokowane` : "Konto zablokowane",
    text:
      "Administrator zablokował to konto, więc nie możesz się zalogować. " +
      "Twoje notatki nie zostały usunięte. Po odblokowaniu zalogujesz się jak zwykle.",
  }),
  wrongPassword: () => ({
    kind: "danger",
    icon: "lock",
    title: "Nieprawidłowa nazwa użytkownika lub hasło",
    text: "Sprawdź, czy dobrze wpisujesz dane. Wielkość liter ma znaczenie.",
  }),
  taken: (name) => ({
    kind: "warning",
    icon: "user",
    title: `Nazwa „${name}” jest już zajęta`,
    text: "Wybierz inną nazwę. Jeśli to Twoje konto, po prostu się zaloguj.",
    action: {
      label: `Zaloguj się jako ${name}`,
      onClick: () => {
        setMode("login");
        $("#auth-form").username.value = name;
        $("#auth-form").password.value = "";
        $("#auth-form").password.focus();
      },
    },
  }),
  offline: () => ({
    kind: "danger",
    icon: "alert",
    title: "Brak połączenia z serwerem",
    text: "Sprawdź, czy API działa (zielona kropka u góry), i spróbuj ponownie.",
  }),
  expired: () => ({
    kind: "info",
    icon: "clock",
    title: "Sesja wygasła",
    text: "Token stracił ważność. Zaloguj się ponownie, żeby kontynuować.",
  }),
  badUsername: () => ({
    kind: "warning",
    icon: "alert",
    title: "Nazwa nie spełnia wymagań",
    text: "Sprawdź listę pod polem.",
  }),
  weakPassword: () => ({
    kind: "warning",
    icon: "lock",
    title: "Hasło nie spełnia wymagań",
    text: "Sprawdź listę pod polem.",
  }),
  other: (message) => ({
    kind: "danger",
    icon: "alert",
    title: "Nie udało się",
    text: message,
  }),
};

// Który komunikat pasuje do błędu z formularza logowania/rejestracji.
function authNoticeFor(err, username) {
  if (err instanceof TypeError) return NOTICES.offline(); // fetch nie doszedł do API
  if (err.message === "User is blocked") return NOTICES.blocked(username);
  if (err.message === "Incorrect username or password") return NOTICES.wrongPassword();
  if (err.message === "Username already taken") return NOTICES.taken(username);
  // 422 z POST /users: Pydantic odrzucił dane, err.field mówi, które pole.
  if (err.status === 422 && err.field === "username") return NOTICES.badUsername();
  if (err.status === 422 && err.field === "password") return NOTICES.weakPassword();
  return NOTICES.other(err.message);
}

function showAuthNotice({ kind, icon: iconName, title, text, action }) {
  const notice = $("#auth-notice");
  notice.className = `notice ${kind}`;
  $("#auth-notice-icon").replaceChildren(icon(iconName));
  $("#auth-notice-title").textContent = title;
  $("#auth-notice-text").textContent = text;
  const button = $("#auth-notice-action");
  button.classList.toggle("hidden", !action);
  if (action) {
    button.textContent = action.label;
    button.onclick = action.onClick;
  }
  // Restart animacji "potrząśnięcia" przy każdej kolejnej nieudanej próbie.
  if (kind !== "info") {
    void notice.offsetWidth;
    notice.classList.add("shake");
  }
}

function hideAuthNotice() {
  $("#auth-notice").classList.add("hidden");
}

async function login(username, password) {
  const data = await api("/token", { method: "POST", form: { username, password } });
  state.token = data.access_token;
  localStorage.setItem(TOKEN_KEY, state.token);
}

async function handleAuth(event) {
  event.preventDefault();
  const form = event.target;
  const username = form.username.value.trim();
  const password = form.password.value;
  const button = $("#auth-submit");
  hideAuthNotice();

  // Przy rejestracji nie wysyłamy danych, które API i tak odrzuci (422).
  if (state.mode === "register" && !renderUsernameRules()) {
    showAuthNotice(NOTICES.badUsername());
    form.username.focus();
    return;
  }
  if (state.mode === "register" && !renderPasswordRules()) {
    showAuthNotice(NOTICES.weakPassword());
    form.password.focus();
    return;
  }
  button.disabled = true;

  try {
    if (state.mode === "register") {
      await api("/users", { method: "POST", json: { username, password } });
      toast(`Konto „${username}” utworzone 🎉`);
    }
    await login(username, password); // po rejestracji od razu logujemy
    form.reset();
    showApp();
  } catch (err) {
    form.password.value = "";
    renderPasswordRules(); // pole wyczyszczone -> lista wraca do szarej
    showAuthNotice(authNoticeFor(err, username));
  } finally {
    button.disabled = false;
  }
}

// notice (opcjonalnie): ramka do pokazania na ekranie logowania, np. NOTICES.expired().
function logout(notice) {
  state.token = null;
  state.notes = [];
  state.me = null;
  state.ownerFilter = "";
  state.users = [];
  state.allNotes = [];
  localStorage.removeItem(TOKEN_KEY);
  setView("notes");
  $("#view-tabs").classList.add("hidden");
  $("#role-badge").classList.add("hidden");
  $("#app-screen").classList.add("hidden");
  $("#user-chip").classList.add("hidden");
  $("#auth-screen").classList.remove("hidden");
  if (notice) showAuthNotice(notice);
  else hideAuthNotice();
  renderAuthRules();
}

// ---------- Widoki ----------

function showApp() {
  const payload = tokenPayload();
  if (!payload || minutesLeft() < 0) return logout();

  hideAuthNotice();
  $("#auth-screen").classList.add("hidden");
  $("#app-screen").classList.remove("hidden");
  $("#user-chip").classList.remove("hidden");
  $("#user-name").textContent = payload.sub;
  $("#user-avatar").textContent = payload.sub.charAt(0);
  $("#user-avatar").style.background = "";
  updateTimer();
  loadMe();
  loadNotes();
}

// Rola NIE jest w tokenie, tylko w bazie, więc pytamy API: GET /users/me.
// Admin widzi plakietkę i zakładkę "Panel admina". Ukrycie zakładki
// zwykłemu użytkownikowi to tylko wygoda: API i tak odda mu 403.
async function loadMe() {
  try {
    state.me = await api("/users/me");
  } catch (err) {
    showError(err);
    return;
  }
  const isAdmin = state.me.role === "admin";
  $("#user-avatar").style.background = avatarColor(state.me.id);
  $("#role-badge").classList.toggle("hidden", !isAdmin);
  $("#view-tabs").classList.toggle("hidden", !isAdmin);
  if (!isAdmin) setView("notes");
}

// Przełączanie zakładek: "Moje notatki" albo "Panel admina".
function setView(view) {
  state.view = view;
  document.querySelectorAll(".view-tab").forEach((t) =>
    t.classList.toggle("active", t.dataset.view === view)
  );
  $("#notes-view").classList.toggle("hidden", view !== "notes");
  $("#admin-view").classList.toggle("hidden", view !== "admin");
  if (view === "admin") loadAdmin();
}

function updateTimer() {
  if (!state.token) return;
  const left = minutesLeft();
  if (left < 0) return logout(NOTICES.expired());
  $("#token-timer").textContent =
    left < 1 ? "token wygasa za chwilę" : `token ważny jeszcze ${left} min`;
}

async function loadNotes() {
  try {
    state.notes = await api("/notes");
    renderNotes();
  } catch (err) {
    showError(err);
  }
}

// Kolor paska notatki wyliczany z id, żeby każda miała "swój".
function accent(id) {
  const colors = ["#5b5bf0", "#e5484d", "#30a46c", "#f76b15", "#8e4ec6", "#0d9488", "#d6409f"];
  return colors[id % colors.length];
}

// Numer notatki "dla ludzi": 1, 2, 3... osobno dla każdego użytkownika.
// note.id to numer wiersza we WSPÓLNEJ tabeli notatek wszystkich użytkowników,
// więc u jednej osoby może wyglądać np. 3, 7, 12. Na ekranie pokazujemy
// pozycję notatki na liście (od najstarszej), liczoną z WSZYSTKICH notatek,
// a nie z wyników wyszukiwania, żeby numer nie skakał przy szukaniu.
// Do API (edycja, usuwanie) dalej wysyłamy prawdziwe note.id.
function noteNumber(note) {
  const ids = state.notes.map((n) => n.id).sort((a, b) => a - b);
  return ids.indexOf(note.id) + 1;
}

function renderNotes() {
  const query = $("#search").value.trim().toLowerCase();
  const notes = state.notes
    .filter((n) => (n.title + " " + n.content).toLowerCase().includes(query))
    .sort((a, b) => a.id - b.id); // od najstarszej (#1) do najnowszej

  const grid = $("#notes-grid");
  grid.replaceChildren();

  notes.forEach((note, i) => {
    const card = document.createElement("article");
    card.className = "note";
    card.style.setProperty("--accent", accent(note.id));
    card.style.animationDelay = `${Math.min(i, 12) * 30}ms`;

    // textContent zamiast innerHTML: treść notatki nie zostanie
    // potraktowana jak HTML (ochrona przed wstrzyknięciem skryptu, XSS).
    const title = document.createElement("h3");
    title.textContent = note.title;
    const content = document.createElement("p");
    content.textContent = note.content;

    const footer = document.createElement("div");
    footer.className = "note-footer";
    const id = document.createElement("span");
    id.className = "note-id";
    id.textContent = `#${noteNumber(note)}`;

    const actions = document.createElement("div");
    actions.className = "note-actions";
    const edit = button("Edytuj", "btn ghost small", () => openEditor(note));
    const del = button("Usuń", "btn ghost small", () => confirmDelete(note));
    actions.append(edit, del);

    footer.append(id, actions);
    card.append(title, content, footer);
    grid.append(card);
  });

  const total = state.notes.length;
  $("#notes-count").textContent = query
    ? `${notes.length} z ${total}`
    : `${total} ${plural(total, "notatka", "notatki", "notatek")}`;
  $("#empty-state").classList.toggle("hidden", notes.length > 0);
  $("#empty-state h2").textContent = total === 0 ? "Brak notatek" : "Nic nie znaleziono";
}

// iconName (opcjonalnie): mała ikonka przed tekstem, np. "trash".
function button(text, className, onClick, iconName) {
  const b = document.createElement("button");
  if (iconName) b.append(icon(iconName));
  b.append(text);
  b.className = className;
  b.addEventListener("click", onClick);
  return b;
}

function plural(n, one, few, many) {
  if (n === 1) return one;
  const last = n % 10;
  const lastTwo = n % 100;
  return last >= 2 && last <= 4 && (lastTwo < 12 || lastTwo > 14) ? few : many;
}

// ---------- Dodawanie / edycja / usuwanie ----------

// asAdmin = true: admin edytuje CUDZĄ notatkę z panelu, więc zapis idzie
// przez PUT /admin/notes/{id} (zwykłe PUT /notes/{id} dałoby mu 404).
// ---------- Limity notatki ----------
// Te same limity co w models.py (NoteCreate). Frontend tylko podpowiada
// (licznik, blokada przycisku "Zapisz"); prawdziwa kontrola jest w API (422).
const NOTE_LIMITS = { title: 25, content: 100 };

// Długość liczona jak w Pythonie: [...text] traktuje emoji jako 1 znak.
// trim(), bo saveNote i tak wysyła tekst bez spacji na początku i końcu.
const charCount = (text) => [...text.trim()].length;

// Odświeża licznik "12/25" przy polu i ustawia komunikat błędu przeglądarki.
// setCustomValidity("...") = pole niepoprawne: formularz się nie zamknie,
// a przeglądarka pokaże ten tekst w dymku przy polu.
function renderNoteCounters() {
  const form = $("#note-form");
  for (const [name, max] of Object.entries(NOTE_LIMITS)) {
    const field = form[name];
    const length = charCount(field.value);
    const counter = document.querySelector(`.char-count[data-for="${name}"]`);
    counter.textContent = `${length}/${max}`;
    counter.classList.toggle("over", length > max);
    counter.classList.toggle("near", length <= max && length >= max * 0.9);
    const label = name === "title" ? "Tytuł" : "Treść";
    let message = "";
    if (length === 0) message = `${label} nie może być pusty.`;
    else if (length > max) message = `${label} może mieć maksymalnie ${max} znaków (masz ${length}).`;
    field.setCustomValidity(message);
  }
  // Przycisk "Zapisz" aktywny tylko, gdy oba pola mieszczą się w limitach.
  // Wyłączony przycisk blokuje też zapis Enterem.
  const valid = form.checkValidity();
  const save = $("#note-save");
  save.disabled = !valid;
  save.title = valid ? "" : "Popraw tytuł albo treść, żeby zapisać";
}

function openEditor(note, asAdmin = false) {
  state.editingId = note ? note.id : null;
  state.editingAsAdmin = asAdmin;
  const form = $("#note-form");
  form.title.value = note ? note.title : "";
  form.content.value = note ? note.content : "";
  let title = "Nowa notatka";
  if (note && asAdmin) title = `Edycja notatki #${note.id} (${ownerName(note)})`;
  else if (note) title = `Edycja notatki #${noteNumber(note)}`;
  $("#note-dialog-title").textContent = title;
  renderNoteCounters();
  $("#note-dialog").returnValue = ""; // Esc nie może "odziedziczyć" poprzedniego "save"
  $("#note-dialog").showModal();
  form.title.focus();
}

async function saveNote() {
  const form = $("#note-form");
  const payload = { title: form.title.value.trim(), content: form.content.value.trim() };
  try {
    if (state.editingId) {
      const prefix = state.editingAsAdmin ? "/admin/notes" : "/notes";
      await api(`${prefix}/${state.editingId}`, { method: "PUT", json: payload });
      toast("Zapisano zmiany ✏️");
    } else {
      await api("/notes", { method: "POST", json: payload });
      toast("Dodano notatkę ✅");
    }
    refreshAll();
  } catch (err) {
    if (err.status === 422) {
      // API odrzuciło dane (np. limity się zmieniły). Otwieramy okno jeszcze
      // raz z tym samym tekstem, żeby nic nie przepadło.
      toast("Notatka nie spełnia limitów. Popraw ją i zapisz ponownie.", "error");
      renderNoteCounters();
      $("#note-dialog").returnValue = "";
      $("#note-dialog").showModal();
      return;
    }
    showError(err);
  }
}

// Okno "czy na pewno?" dla każdej nieodwracalnej akcji.
// onOk uruchamia się tylko po kliknięciu czerwonego przycisku.
function confirmAction({ title, text, okText }, onOk) {
  const dialog = $("#confirm-dialog");
  $("#confirm-title").textContent = title;
  $("#confirm-text").textContent = text;
  $("#confirm-ok").textContent = okText;
  dialog.returnValue = "";
  dialog.showModal();
  dialog.addEventListener(
    "close",
    async () => {
      if (dialog.returnValue !== "ok") return;
      try {
        await onOk();
      } catch (err) {
        showError(err);
      }
    },
    { once: true }
  );
}

function confirmDelete(note) {
  confirmAction(
    {
      title: "Usunąć notatkę?",
      text: `„${note.title}” zostanie usunięta na zawsze.`,
      okText: "Usuń",
    },
    async () => {
      await api(`/notes/${note.id}`, { method: "DELETE" });
      toast("Usunięto notatkę 🗑️");
      refreshAll();
    }
  );
}

// Po każdej zmianie odświeżamy "Moje notatki" i (jeśli otwarty) panel admina,
// bo admin może zmienić też własną notatkę z poziomu panelu.
function refreshAll() {
  loadNotes();
  if (state.view === "admin") loadAdmin();
}

// ---------- Panel admina ----------
// Każdy przycisk to jeden endpoint z admin.py. Gdyby ktoś "odkrył" panel
// w przeglądarce bez roli admina, API i tak odpowie 403.

async function loadAdmin() {
  try {
    // Dwa requesty naraz: Promise.all czeka, aż wrócą oba.
    const [users, notes] = await Promise.all([api("/admin/users"), api("/admin/notes")]);
    state.users = users.sort((a, b) => a.id - b.id);
    state.allNotes = notes.sort((a, b) => a.id - b.id);
    renderAdmin();
  } catch (err) {
    showError(err);
  }
}

function renderAdmin() {
  renderSummary();
  renderOwnerFilter();
  renderUsers();
  renderAllNotes();
}

// Nazwa właściciela notatki po user_id (z listy użytkowników).
function ownerName(note) {
  const owner = state.users.find((u) => u.id === note.user_id);
  return owner ? owner.username : `użytkownik ${note.user_id}`;
}

// Stały kolor kółka dla danego konta (to samo id = ten sam kolor wszędzie).
function avatarColor(userId) {
  const colors = ["#5b5bf0", "#8e4ec6", "#30a46c", "#f76b15", "#0d9488", "#d6409f", "#e5484d"];
  return colors[(userId - 1) % colors.length];
}

function notesOf(user) {
  return state.allNotes.filter((n) => n.user_id === user.id).length;
}

// "4 użytkowników · 1 zablokowany · 9 notatek łącznie"
function renderSummary() {
  const users = state.users.length;
  const blocked = state.users.filter((u) => !u.is_active).length;
  const notes = state.allNotes.length;
  $("#admin-summary").textContent = [
    `${users} ${plural(users, "użytkownik", "użytkowników", "użytkowników")}`,
    `${blocked} ${plural(blocked, "zablokowany", "zablokowanych", "zablokowanych")}`,
    `${notes} ${plural(notes, "notatka", "notatki", "notatek")} łącznie`,
  ].join(" · ");
}

// Lista "Właściciel: ..." budowana z aktualnych użytkowników.
// Jeśli wybrany właściciel zniknął (usunięte konto), wracamy do "wszyscy".
function renderOwnerFilter() {
  const select = $("#owner-filter");
  if (!state.users.some((u) => String(u.id) === state.ownerFilter)) state.ownerFilter = "";
  const options = [["", "Właściciel: wszyscy"]].concat(
    state.users.map((u) => [String(u.id), `Właściciel: ${u.username}`])
  );
  select.replaceChildren(
    ...options.map(([value, text]) => {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = text;
      return option;
    })
  );
  select.value = state.ownerFilter;
}

// Kółko z pierwszą literą + nazwa (kolor stały dla danego id).
function userBadge(userId, name, suffix) {
  const wrap = document.createElement("span");
  wrap.className = "user-cell";
  const avatar = document.createElement("span");
  avatar.className = "avatar sm";
  avatar.style.background = avatarColor(userId);
  avatar.textContent = name.charAt(0);
  const label = document.createElement("span");
  label.textContent = name;
  wrap.append(avatar, label);
  if (suffix) {
    const small = document.createElement("small");
    small.className = "muted";
    small.textContent = suffix;
    wrap.append(small);
  }
  return wrap;
}

function pill(text, kind, iconName) {
  const span = document.createElement("span");
  span.className = `pill ${kind}`;
  if (iconName) span.append(icon(iconName));
  span.append(text);
  return span;
}

function hint(text) {
  const em = document.createElement("em");
  em.className = "muted small";
  em.textContent = text;
  return em;
}

function cell(...children) {
  const td = document.createElement("td");
  td.append(...children);
  return td;
}

function renderUsers() {
  const body = $("#users-body");
  body.replaceChildren();

  state.users.forEach((user) => {
    const isMe = state.me && user.id === state.me.id;
    const isAdmin = user.role === "admin";

    const role = isAdmin ? pill("admin", "admin", "shield") : pill("user", "neutral", "user");
    const status = user.is_active
      ? pill("Aktywny", "ok", "check")
      : pill("Zablokowany", "blocked", "ban");

    // Adminów (w tym siebie) nie da się zablokować ani usunąć: API da 403
    // ("Cannot change an admin"), więc zamiast przycisków jest wyjaśnienie.
    const actions = document.createElement("div");
    actions.className = "row-actions";
    if (isMe) {
      actions.append(hint("Nie możesz zmienić siebie"));
    } else if (isAdmin) {
      actions.append(hint("Admina nie można zablokować ani usunąć"));
    } else {
      const toggle = user.is_active
        ? button("Zablokuj", "btn outline xs", () => blockUser(user), "ban")
        : button("Odblokuj", "btn soft-ok xs", () => unblockUser(user), "undo");
      const del = button("Usuń", "btn soft-danger xs", () => deleteUser(user), "trash");
      actions.append(toggle, del);
    }

    const tr = document.createElement("tr");
    if (!user.is_active) tr.className = "is-blocked";
    tr.append(
      cell(userBadge(user.id, user.username, isMe ? "(to ty)" : "")),
      cell(role),
      cell(status),
      cell(`${notesOf(user)}`),
      cell(actions)
    );
    tr.children[3].className = "num";
    body.append(tr);
  });
}

function renderAllNotes() {
  const body = $("#all-notes-body");
  body.replaceChildren();

  const notes = state.ownerFilter
    ? state.allNotes.filter((n) => String(n.user_id) === state.ownerFilter)
    : state.allNotes;

  if (notes.length === 0) {
    const td = cell("Brak notatek.");
    td.colSpan = 5;
    td.className = "muted center";
    const tr = document.createElement("tr");
    tr.append(td);
    body.append(tr);
  }

  notes.forEach((n) => {
    // textContent (przez cell/append), a nie innerHTML: cudza treść
    // nie może wstrzyknąć skryptu do panelu admina (XSS).
    const id = document.createElement("span");
    id.className = "muted mono";
    id.textContent = `#${n.id}`;
    const title = document.createElement("strong");
    title.className = "clip title";
    title.textContent = n.title;
    title.title = n.title; // pełny tytuł w dymku po najechaniu myszką
    const content = document.createElement("span");
    content.className = "clip muted";
    content.textContent = n.content;
    content.title = n.content;

    const isMine = state.me && n.user_id === state.me.id;
    const owner = userBadge(n.user_id, ownerName(n), isMine ? "(to ty)" : "");

    const actions = document.createElement("div");
    actions.className = "row-actions";
    actions.append(
      button("Edytuj", "btn soft-primary xs", () => openEditor(n, true), "pencil"),
      button("Usuń", "btn soft-danger xs", () => adminDeleteNote(n), "trash")
    );

    const tr = document.createElement("tr");
    tr.append(cell(id), cell(title), cell(content), cell(owner), cell(actions));
    body.append(tr);
  });
}

// POST /admin/users/{id}/block. Blokada działa od razu: stary token
// użytkownika też dostanie 403, bo API czyta is_active z bazy.
function blockUser(user) {
  confirmAction(
    {
      title: `Zablokować „${user.username}”?`,
      text: "Nie zaloguje się, a otwarta sesja przestanie działać. Notatki zostają, możesz go później odblokować.",
      okText: "Zablokuj",
    },
    async () => {
      await api(`/admin/users/${user.id}/block`, { method: "POST" });
      toast(`Zablokowano „${user.username}” 🔒`);
      loadAdmin();
    }
  );
}

// POST /admin/users/{id}/unblock. Odwracalne, więc bez pytania.
async function unblockUser(user) {
  try {
    await api(`/admin/users/${user.id}/unblock`, { method: "POST" });
    toast(`Odblokowano „${user.username}” 🔓`);
    loadAdmin();
  } catch (err) {
    showError(err);
  }
}

// DELETE /admin/users/{id}: konto i WSZYSTKIE jego notatki, bez cofania.
function deleteUser(user) {
  const count = state.allNotes.filter((n) => n.user_id === user.id).length;
  confirmAction(
    {
      title: `Usunąć konto „${user.username}”?`,
      text:
        `Konto i ${count} ${plural(count, "notatka", "notatki", "notatek")} ` +
        "znikną na zawsze. Tego nie da się cofnąć.",
      okText: "Usuń konto",
    },
    async () => {
      await api(`/admin/users/${user.id}`, { method: "DELETE" });
      toast(`Usunięto konto „${user.username}” 🗑️`);
      loadAdmin();
    }
  );
}

// DELETE /admin/notes/{id}: dowolna notatka, także cudza.
function adminDeleteNote(note) {
  confirmAction(
    {
      title: "Usunąć notatkę?",
      text: `„${note.title}” (właściciel: ${ownerName(note)}) zostanie usunięta na zawsze.`,
      okText: "Usuń",
    },
    async () => {
      await api(`/admin/notes/${note.id}`, { method: "DELETE" });
      toast("Usunięto notatkę 🗑️");
      refreshAll();
    }
  );
}

// ---------- Podgląd tokenu ----------

function showToken() {
  const [h, p, s] = state.token.split(".");
  const raw = $("#jwt-raw");
  raw.replaceChildren();
  [[h, "h"], [p, "p"], [s, "s"]].forEach(([text, cls], i) => {
    const span = document.createElement("span");
    span.className = cls;
    span.textContent = text;
    raw.append(span);
    if (i < 2) raw.append(".");
  });
  $("#jwt-header").textContent = JSON.stringify(decodePart(h), null, 2);
  const payload = decodePart(p);
  $("#jwt-payload").textContent = JSON.stringify(payload, null, 2);
  $("#jwt-exp").textContent =
    `"exp" = ${payload.exp} sekund od 1.01.1970 = ` +
    new Date(payload.exp * 1000).toLocaleString("pl-PL");
  $("#token-dialog").showModal();
}

// ---------- Drobiazgi ----------

// Ikony SVG (styl "lucide"): stałe teksty z kodu, więc innerHTML jest tu
// bezpieczne. Danych od użytkownika NIGDY nie wstawiamy przez innerHTML.
const ICONS = {
  shield:
    '<path d="M20 13c0 5-3.5 7.5-7.66 8.95a1 1 0 0 1-.67-.01C7.5 20.5 4 18 4 13V6a1 1 0 0 1 1-1c2 0 4.5-1.2 6.24-2.72a1.17 1.17 0 0 1 1.52 0C14.51 3.81 17 5 19 5a1 1 0 0 1 1 1z"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M20 21a8 8 0 0 0-16 0"/>',
  check: '<circle cx="12" cy="12" r="10"/><path d="m9 12 2 2 4-4"/>',
  ban: '<circle cx="12" cy="12" r="10"/><path d="m4.9 4.9 14.2 14.2"/>',
  undo: '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/><path d="M3 3v5h5"/>',
  trash:
    '<path d="M3 6h18"/><path d="M19 6v14a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2V6"/><path d="M8 6V4a2 2 0 0 1 2-2h4a2 2 0 0 1 2 2v2"/>',
  pencil:
    '<path d="M21.17 6.81a1 1 0 0 0-3.99-3.99L3.84 16.17a2 2 0 0 0-.5.83l-1.32 4.35a.5.5 0 0 0 .62.62l4.35-1.32a2 2 0 0 0 .83-.5z"/><path d="m15 5 4 4"/>',
  "pen-square":
    '<path d="M12 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"/><path d="M18.38 2.62a1 1 0 0 1 3 3l-9.01 9.02a2 2 0 0 1-.85.5l-2.88.84a.5.5 0 0 1-.62-.62l.84-2.87a2 2 0 0 1 .5-.86z"/>',
  circle: '<circle cx="12" cy="12" r="10"/>',
  x: '<circle cx="12" cy="12" r="10"/><path d="m15 9-6 6M9 9l6 6"/>',
  lock: '<rect width="18" height="11" x="3" y="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
  alert: '<circle cx="12" cy="12" r="10"/><path d="M12 8v4M12 16h.01"/>',
  clock: '<circle cx="12" cy="12" r="10"/><path d="M12 6v6l4 2"/>',
  moon: '<path d="M12 3a6 6 0 0 0 9 9 9 9 0 1 1-9-9Z"/>',
  sun:
    '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/>',
};

function icon(name) {
  const span = document.createElement("span");
  span.className = "icon";
  span.innerHTML =
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" ' +
    `stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name]}</svg>`;
  return span;
}

function toast(message, type = "ok") {
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  $("#toasts").append(el);
  setTimeout(() => el.remove(), 3500);
}

// Błąd z API jako czerwony dymek, chyba że api() już go obsłużyło
// (wylogowanie po 401 albo blokadzie): wtedy jeden komunikat zamiast kilku.
function showError(err) {
  if (!err.handled) toast(err.message, "error");
}

async function checkHealth() {
  const el = $("#api-status");
  try {
    const res = await fetch(API + "/health");
    if (!res.ok) throw new Error();
    el.className = "status up";
    el.querySelector(".status-text").textContent = "API działa";
  } catch {
    el.className = "status down";
    el.querySelector(".status-text").textContent = "API nie odpowiada";
  }
}

function setTheme(theme) {
  document.documentElement.dataset.theme = theme;
  $("#theme-btn").replaceChildren(icon(theme === "dark" ? "sun" : "moon"));
  localStorage.setItem("notes_theme", theme);
}

// ---------- Start ----------

document.querySelectorAll(".tab").forEach((t) =>
  t.addEventListener("click", () => setMode(t.dataset.tab))
);
$("#auth-form").addEventListener("submit", handleAuth);
// Inna nazwa użytkownika = komunikat o blokadzie już nieaktualny.
$("#auth-form").username.addEventListener("input", hideAuthNotice);
$("#auth-form").password.addEventListener("input", renderPasswordRules);
$("#auth-form").username.addEventListener("input", renderUsernameRules);
renderAuthRules();
$("#logout-btn").addEventListener("click", () => logout());
$("#token-btn").addEventListener("click", showToken);
$("#new-note-btn").addEventListener("click", () => openEditor(null));
document.querySelectorAll(".view-tab").forEach((t) =>
  t.addEventListener("click", () => setView(t.dataset.view))
);
$("#search").addEventListener("input", renderNotes);
$("#owner-filter").addEventListener("change", (e) => {
  state.ownerFilter = e.target.value;
  renderAllNotes();
});
// Ikony wpisane w HTML jako <span data-icon="...">.
document.querySelectorAll("[data-icon]").forEach((el) => el.replaceWith(icon(el.dataset.icon)));
$("#note-form").title.addEventListener("input", renderNoteCounters);
$("#note-form").content.addEventListener("input", renderNoteCounters);
$("#note-dialog").addEventListener("close", () => {
  if ($("#note-dialog").returnValue === "save") saveNote();
});
$("#theme-btn").addEventListener("click", () =>
  setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark")
);

setTheme(
  localStorage.getItem("notes_theme") ||
    (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light")
);
checkHealth();
setInterval(checkHealth, 15000);
setInterval(updateTimer, 30000);
if (state.token) showApp();
