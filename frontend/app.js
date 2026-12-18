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
    if (res.status === 401 && state.token && path !== "/token") {
      logout("Sesja wygasła, zaloguj się ponownie.");
    }
    throw new Error(errorMessage(data, res.status));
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
  state.mode = mode;
  document.querySelectorAll(".tab").forEach((t) =>
    t.classList.toggle("active", t.dataset.tab === mode)
  );
  $("#auth-submit").textContent = mode === "login" ? "Zaloguj się" : "Załóż konto";
  $("#auth-form").password.autocomplete =
    mode === "login" ? "current-password" : "new-password";
  $("#auth-error").textContent = "";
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
  $("#auth-error").textContent = "";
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
    $("#auth-error").textContent = err.message;
  } finally {
    button.disabled = false;
  }
}

function logout(message) {
  state.token = null;
  state.notes = [];
  localStorage.removeItem(TOKEN_KEY);
  $("#app-screen").classList.add("hidden");
  $("#user-chip").classList.add("hidden");
  $("#auth-screen").classList.remove("hidden");
  if (message) toast(message, "error");
}

// ---------- Widoki ----------

function showApp() {
  const payload = tokenPayload();
  if (!payload || minutesLeft() < 0) return logout();

  $("#auth-screen").classList.add("hidden");
  $("#app-screen").classList.remove("hidden");
  $("#user-chip").classList.remove("hidden");
  $("#user-name").textContent = payload.sub;
  $("#user-avatar").textContent = payload.sub.charAt(0);
  updateTimer();
  loadNotes();
}

function updateTimer() {
  if (!state.token) return;
  const left = minutesLeft();
  if (left < 0) return logout("Token wygasł, zaloguj się ponownie.");
  $("#token-timer").textContent =
    left < 1 ? "token wygasa za chwilę" : `token ważny jeszcze ${left} min`;
}

async function loadNotes() {
  try {
    state.notes = await api("/notes");
    renderNotes();
  } catch (err) {
    toast(err.message, "error");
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

function button(text, className, onClick) {
  const b = document.createElement("button");
  b.textContent = text;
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

function openEditor(note) {
  state.editingId = note ? note.id : null;
  const form = $("#note-form");
  form.title.value = note ? note.title : "";
  form.content.value = note ? note.content : "";
  $("#note-dialog-title").textContent = note ? `Edycja notatki #${noteNumber(note)}` : "Nowa notatka";
  $("#note-dialog").returnValue = ""; // Esc nie może "odziedziczyć" poprzedniego "save"
  $("#note-dialog").showModal();
  form.title.focus();
}

async function saveNote() {
  const form = $("#note-form");
  const payload = { title: form.title.value.trim(), content: form.content.value.trim() };
  try {
    if (state.editingId) {
      await api(`/notes/${state.editingId}`, { method: "PUT", json: payload });
      toast("Zapisano zmiany ✏️");
    } else {
      await api("/notes", { method: "POST", json: payload });
      toast("Dodano notatkę ✅");
    }
    loadNotes();
  } catch (err) {
    toast(err.message, "error");
  }
}

function confirmDelete(note) {
  const dialog = $("#confirm-dialog");
  $("#confirm-text").textContent = `„${note.title}” zostanie usunięta na zawsze.`;
  dialog.returnValue = "";
  dialog.showModal();
  dialog.addEventListener(
    "close",
    async () => {
      if (dialog.returnValue !== "ok") return;
      try {
        await api(`/notes/${note.id}`, { method: "DELETE" });
        toast("Usunięto notatkę 🗑️");
        loadNotes();
      } catch (err) {
        toast(err.message, "error");
      }
    },
    { once: true }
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

function toast(message, type = "ok") {
  const el = document.createElement("div");
  el.className = `toast ${type}`;
  el.textContent = message;
  $("#toasts").append(el);
  setTimeout(() => el.remove(), 3500);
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
  $("#theme-btn").textContent = theme === "dark" ? "☀️" : "🌙";
  localStorage.setItem("notes_theme", theme);
}

// ---------- Start ----------

document.querySelectorAll(".tab").forEach((t) =>
  t.addEventListener("click", () => setMode(t.dataset.tab))
);
$("#auth-form").addEventListener("submit", handleAuth);
$("#logout-btn").addEventListener("click", () => logout());
$("#token-btn").addEventListener("click", showToken);
$("#new-note-btn").addEventListener("click", () => openEditor(null));
$("#search").addEventListener("input", renderNotes);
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
