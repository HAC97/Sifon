"use strict";

const $ = (id) => document.getElementById(id);

function show(el, visible) {
  el.hidden = !visible;
}

function showError(message) {
  const el = $("error");
  el.textContent = message || "";
  show(el, Boolean(message));
}

// A failed request carries the HTTP status (none when the server did not answer) and the server's
// error code (QUEUE_FULL, ...) next to the message.
async function request(path, options) {
  let res;
  try {
    res = await fetch(path, options);
  } catch {
    throw new Error("No se pudo conectar con el servidor local.");
  }
  let body = null;
  try {
    body = await res.json();
  } catch {
    // non-JSON body, handled below
  }
  if (!res.ok) {
    const error = new Error((body && body.error_message) || "La solicitud no es válida.");
    error.code = body && body.error_code;
    error.status = res.status;
    throw error;
  }
  return { body, revision: res.headers.get("ETag") };
}

async function api(path, options) {
  return (await request(path, options)).body;
}

function postJson(path, data) {
  return api(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
}

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

function formatDuration(seconds) {
  if (!seconds) return "";
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = Math.floor(seconds % 60);
  const pad = (n) => String(n).padStart(2, "0");
  return h > 0 ? `${h}:${pad(m)}:${pad(s)}` : `${m}:${pad(s)}`;
}

function formatSpeed(bytesPerSecond) {
  if (!bytesPerSecond) return "";
  return `${(bytesPerSecond / 1048576).toFixed(1)} MB/s`;
}

const isLink = (text) => typeof text === "string" && /^https?:\/\//i.test(text.trim());

// Focus is lost when the control that had it was hidden or disabled under the user's fingers:
// a keyboard user is then back at the top of the page and a screen reader says nothing.
function focusLost() {
  const active = document.activeElement;
  return !active || active === document.body || active.disabled || active.closest("[hidden]") !== null;
}

const languageNames = (() => {
  try {
    return new Intl.DisplayNames(["es"], { type: "language" });
  } catch {
    return null;
  }
})();

// "es-419" -> "español (Latinoamérica)"; YouTube's "en-orig" is plain English.
function languageLabel(code) {
  const tag = code.replace(/_/g, "-").replace(/-orig$/, "");
  try {
    return (languageNames && languageNames.of(tag)) || code;
  } catch {
    return code;
  }
}

// --- preferences ----------------------------------------------------------------------------
// The server's data folder is where preferences and history live. This page keeps a copy in memory
// with the revision it read: a change is painted at once and sent in order, and when another window
// wrote in between (412) both documents are read again and the change is applied to the new ones.
// Preferences are written only when a download starts: looking at the options changes nothing.

const PREFS_KEY = "sifon.prefs"; // localStorage of the versions that kept them in the browser
const HISTORY_KEY = "sifon.history";
const MAX_SITES = 200;
const MAX_STATE_BYTES = 512 * 1024; // the server refuses a bigger document (413)
const NEVER_SAVED = '"none"';

const docs = {
  prefs: { value: {}, revision: null, pending: [] },
  history: { value: [], revision: null, pending: [] },
};
let writing = Promise.resolve();

function isPlainObject(value) {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function loadPrefs() {
  return docs.prefs.value;
}

async function readDoc(name) {
  const doc = docs[name];
  const { body, revision } = await request(`/api/${name}`);
  doc.revision = revision;
  doc.value = doc.pending.reduce((value, change) => change(value), body);
}

async function writeDoc(name) {
  const doc = docs[name];
  for (let attempt = 0; doc.pending.length && attempt < 5; attempt += 1) {
    if (doc.revision === null) await readDoc(name); // it could not be read before: never write blind
    const sent = doc.pending.length;
    const body = JSON.stringify(doc.value);
    try {
      const answer = await request(`/api/${name}`, {
        method: "PUT",
        headers: { "Content-Type": "application/json", "If-Match": doc.revision },
        body,
        keepalive: body.length < 20000, // finishes even if the page is closed (64 KB is the browser's limit)
      });
      doc.revision = answer.revision;
      doc.pending.splice(0, sent);
    } catch (error) {
      if (error.status !== 412) throw error;
      await readDoc("prefs"); // first: whether there is a history at all depends on them
      await readDoc("history");
      applyNotifyPref();
      renderHistory();
    }
  }
  if (doc.pending.length) throw new Error("Otra ventana está guardando a la vez.");
}

function flushState() {
  writing = writing.then(async () => {
    try {
      for (const name of ["prefs", "history"]) await writeDoc(name);
      show($("unsaved"), false);
      return true;
    } catch {
      show($("unsaved"), true);
      return false;
    }
  });
  return writing;
}

// `change` takes the document and returns the new one. It can run again over a newer version.
// Resolves to whether the server has it.
function updateDoc(name, change) {
  docs[name].pending.push(change);
  docs[name].value = change(docs[name].value);
  return flushState();
}

function savePrefs(changes) {
  return updateDoc("prefs", (prefs) => ({ ...prefs, ...(typeof changes === "function" ? changes(prefs) : changes) }));
}

function readOldCopy(key) {
  try {
    return JSON.parse(localStorage.getItem(key));
  } catch {
    return null; // unreadable or blocked storage: nothing to bring over
  }
}

// Reads the server's copy. What an older version left in this browser is brought over only into
// documents that were never saved, and then dropped: an old copy must not bring back a deleted history.
async function syncState() {
  try {
    await readDoc("prefs");
    await readDoc("history");
  } catch {
    showError("No se pudieron leer tus preferencias ni el historial. Recargá la página para probar de nuevo.");
    return;
  }
  const oldPrefs = readOldCopy(PREFS_KEY);
  const oldHistory = readOldCopy(HISTORY_KEY);
  // Read before the preferences are saved: saving them with the history off marks it as emptied.
  const migrateHistory = docs.history.revision === NEVER_SAVED && Array.isArray(oldHistory);
  let saved = true;
  if (docs.prefs.revision === NEVER_SAVED && isPlainObject(oldPrefs)) {
    saved = await updateDoc("prefs", (prefs) => (docs.prefs.revision === NEVER_SAVED ? oldPrefs : prefs));
  }
  if (saved && migrateHistory && historyOn()) {
    saved = await updateDoc("history", (entries) => (docs.history.revision === NEVER_SAVED ? cleanHistory(oldHistory) : entries));
  }
  if (!saved) return; // still in localStorage: the next start tries again
  try {
    localStorage.removeItem(PREFS_KEY);
    localStorage.removeItem(HISTORY_KEY);
  } catch {
    // blocked storage: there was nothing to remove
  }
}

function siteOf(url) {
  try {
    return new URL(url).hostname.toLowerCase().replace(/^www\./, "");
  } catch {
    return "";
  }
}

function savedSites(prefs = loadPrefs()) {
  const sites = prefs.sites;
  return isPlainObject(sites) ? sites : {};
}

function setIfOption(select, value) {
  if ([...select.options].some((option) => option.value === value)) select.value = value;
}

// The preferred height, or the closest one below it; the smallest one when all are above.
function pickHeight(heights, preferred) {
  const want = Number(preferred);
  if (!want || heights.length === 0) return "best";
  const fit = heights.filter((height) => height <= want); // heights arrive sorted high to low
  return String(fit.length ? fit[0] : heights[heights.length - 1]);
}

// A track in the preferred language: the exact tag, or a regional variant of it ("es" -> "es-419").
function pickLanguage(codes, preferred) {
  if (typeof preferred !== "string" || !preferred) return "";
  return codes.find((code) => code === preferred) || codes.find((code) => code.startsWith(`${preferred}-`)) || "";
}

// What pickHeight chose for the video on screen. The height is only remembered when the person
// changed it, so a 720p-only video does not turn a 1080p preference into 720p.
let autoHeight = "best";

function applyPrefs(heights) {
  const prefs = loadPrefs();
  const mode = savedSites()[siteOf(pageUrl())] === "audio" ? "audio" : "video";
  document.querySelector(`input[name="mode"][value="${mode}"]`).checked = true;
  autoHeight = pickHeight(heights, prefs.height);
  $("height").value = autoHeight;
  setIfOption($("container"), prefs.container);
  setIfOption($("audio-format"), prefs.audio_format);
  setIfOption($("name-template"), prefs.name_template);
  $("gentle").checked = prefs.gentle === true;
  const subtitleCodes = [...$("subtitles").options].map((option) => option.value).filter(Boolean);
  $("subtitles").value = pickLanguage(subtitleCodes, prefs.subtitles);
  const audioCodes = [...$("audio-lang").options].map((option) => option.value).filter(Boolean);
  $("audio-lang").value = pickLanguage(audioCodes, prefs.audio_lang);
  syncModeOptions();
}

function rememberChoice(url, choice) {
  const site = siteOf(url);
  const changes = { name_template: choice.name_template, gentle: choice.gentle };
  if (choice.mode === "audio") {
    changes.audio_format = choice.audio_format;
  } else {
    changes.container = choice.container;
    if (choice.height !== autoHeight) changes.height = choice.height;
  }
  // A language is only remembered when there was a choice to make ("" = none / the default).
  if (!$("subs-opt").hidden) changes.subtitles = choice.subtitles || "";
  if (!$("lang-opt").hidden) changes.audio_lang = choice.audio_lang || "";
  savePrefs((prefs) => {
    if (!site) return changes;
    const sites = { ...savedSites(prefs) };
    delete sites[site]; // inserted again at the end: the oldest sites are the first to go
    sites[site] = choice.mode;
    const names = Object.keys(sites);
    for (const name of names.slice(0, Math.max(0, names.length - MAX_SITES))) delete sites[name];
    if (!sessionBrowser) return { ...changes, sites };
    // Sites where the person chose to use their browser session; next time it is used from the search on.
    const sessionSites = savedSessionSites(prefs).filter((name) => name !== site);
    if (choice.use_browser_cookies) sessionSites.push(site);
    return { ...changes, sites, session_sites: sessionSites.slice(-MAX_SITES) };
  });
  syncSiteNote();
}

// What sifón will do by itself on the site of the link in the field, before searching.
function noteSite() {
  return current ? siteOf(pageUrl()) : siteOf(source ? source.referer : $("url").value.trim());
}

function syncSiteNote() {
  const site = noteSite();
  const parts = [];
  if (site && savedSites()[site] === "audio") parts.push("solo audio");
  if (site && sessionBrowser && savedSessionSites().includes(site)) parts.push(`tu sesión de ${sessionBrowser}`);
  $("site-note-text").textContent = parts.length ? `En ${site} se usa ${parts.join(" y ")}.` : "";
  show($("site-note"), parts.length > 0);
}

function forgetSite() {
  const site = noteSite();
  savePrefs((prefs) => {
    const sites = { ...savedSites(prefs) };
    delete sites[site];
    return { sites, session_sites: savedSessionSites(prefs).filter((name) => name !== site) };
  });
  $("use-session").checked = false;
  syncMoreSummary();
  syncSiteNote();
  announce(`${site} olvidado`);
  if (focusLost()) $(locked ? "title" : "url").focus();
}

// "Más opciones" is folded: say outside what it holds that is not the default.
function syncMoreSummary() {
  const parts = [];
  if (!$("subs-opt").hidden && $("subtitles").value) parts.push(`subtítulos en ${languageLabel($("subtitles").value)}`);
  if (!$("lang-opt").hidden && $("audio-lang").value) parts.push(`audio en ${languageLabel($("audio-lang").value)}`);
  if ($("name-template").value !== "title_id") parts.push(TEMPLATE_NAMES[$("name-template").value]);
  if ($("gentle").checked) parts.push("modo suave");
  if (sessionBrowser && $("use-session").checked) parts.push("con tu sesión");
  $("more-chosen").textContent = parts.length ? `: ${parts.join(", ")}` : "";
}

// --- search ---------------------------------------------------------------------------------

const PLAYLIST_HEIGHTS = [2160, 1440, 1080, 720, 480, 360];

let searching = false;
let searchId = 0; // an answer that is not for the last search is dropped
let running = 0; // downloads in the list that have not ended yet
let locked = false;
let current = null; // what the card shows: the /api/info answer plus the link it came from
let sessionBrowser = null; // "Zen", "Firefox"...: whose session the server can use, if any
let source = null; // {referer, title}: the page a video was found on by the bookmarklet
let forceSession = false; // "Probar con mi sesión" asked for it on the next search

// The page the video belongs to: where preferences and the session are remembered.
function pageUrl() {
  return current.source ? current.source.referer : current.url;
}

function savedSessionSites(prefs = loadPrefs()) {
  const sites = prefs.session_sites;
  return Array.isArray(sites) ? sites.filter((site) => typeof site === "string") : [];
}

// The logo moves while anything is happening: a search or any download in the list.
function syncBusy() {
  document.body.classList.toggle("busy", searching || running > 0);
}

function setSearching(on) {
  searching = on;
  $("fetch").disabled = on;
  $("paste").disabled = on;
  $("fetch").textContent = on ? "Buscando…" : "Buscar";
  syncBusy();
}

// The link changed under a running search: its answer is about another video.
function dropSearch() {
  searchId += 1;
  if (searching) setSearching(false);
}

function selectedMode() {
  return document.querySelector('input[name="mode"]:checked').value;
}

function syncModeOptions() {
  const audio = selectedMode() === "audio";
  const video = current !== null && current.kind === "video";
  show($("video-opt"), !audio);
  show($("audio-opt"), audio);
  show($("subs-opt"), video && !audio && $("subtitles").options.length > 1);
  show($("lang-opt"), video && $("audio-lang").options.length > 2);
  syncMoreSummary();
}

// Once the video is found the link is fixed and the x is the only way to start over.
function setLocked(on) {
  locked = on;
  $("url").readOnly = on;
  $("url-form").classList.toggle("locked", on);
  document.body.classList.toggle("found", on); // the header shrinks so that Descargar fits on screen
  show($("paste"), !on);
  show($("fetch"), !on);
  show($("clear"), on);
}

// Downloads already in the list keep going: starting over only clears the search.
function resetToSearch() {
  setLocked(false);
  current = null;
  source = null;
  forceSession = false;
  $("url").value = "";
  showError("");
  show($("card"), false);
  show($("sources"), false);
  document.querySelector('input[name="mode"][value="video"]').checked = true;
  $("audio-format").value = "mp3";
  $("container").value = "mp4";
  syncModeOptions();
  syncSiteNote();
  $("url").focus();
}

function fillSelect(select, items) {
  select.replaceChildren(
    ...items.map(([value, text]) => {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = text;
      return option;
    }),
  );
}

function checkedEntries() {
  return [...$("entries").querySelectorAll("input:checked")].map((box) => current.entries[Number(box.value)]);
}

function syncPlaylistCount() {
  const count = checkedEntries().length;
  const total = current.entries.length;
  $("playlist-count").textContent = `${count} de ${total} videos elegidos`;
  $("select-all").textContent = count === total ? "Ninguno" : "Todos";
  $("download").textContent = count === 1 ? "Descargar 1 video" : `Descargar ${count} videos`;
  $("download").disabled = count === 0;
}

function renderEntries(entries) {
  $("entries").replaceChildren(
    ...entries.map((entry, index) => {
      const item = document.createElement("li");
      const label = document.createElement("label");
      const box = document.createElement("input");
      box.type = "checkbox";
      box.checked = true;
      box.value = String(index);
      box.addEventListener("change", syncPlaylistCount);
      const title = document.createElement("span");
      title.textContent = entry.title;
      label.append(box, title);
      const length = formatDuration(entry.duration);
      if (length) {
        const small = document.createElement("small");
        small.textContent = length;
        label.append(small);
      }
      item.append(label);
      return item;
    }),
  );
}

function renderInfo(info, url, source, usedSession) {
  current = { ...info, url, source, usedSession };
  const playlist = info.kind === "playlist";
  $("card").setAttribute("aria-label", playlist ? "Lista encontrada" : "Video encontrado");
  // A bare stream (master.m3u8) has no real title: the page it came from does.
  $("title").textContent = (source && source.title) || info.title;
  const extra = playlist ? `${info.entries.length} videos` : formatDuration(info.duration);
  $("byline").textContent = [info.uploader, extra].filter(Boolean).join(" · ");

  const thumb = $("thumb");
  if (info.thumbnail) {
    thumb.src = info.thumbnail;
    show(thumb, true);
  } else {
    thumb.removeAttribute("src");
    show(thumb, false);
  }

  // A flat list does not say which heights each video has: offer the usual ones as a cap.
  const heights = playlist ? PLAYLIST_HEIGHTS : info.heights;
  fillSelect($("height"), [["best", "Mejor calidad"], ...heights.map((height) => [String(height), `${height}p`])]);
  const subtitles = playlist ? [] : info.subtitles || [];
  fillSelect($("subtitles"), [
    ["", "Sin subtítulos"],
    ...subtitles.map((track) => [track.code, `${languageLabel(track.code)}${track.automatic ? " (automáticos)" : ""}`]),
  ]);
  const languages = playlist ? [] : info.audio_languages || [];
  const hasOriginal = languages.some((lang) => lang.original);
  fillSelect($("audio-lang"), [
    ["", hasOriginal ? "Original" : "El que elija el sitio"],
    ...languages.map((lang) => [lang.code, `${languageLabel(lang.code)}${lang.original ? " (original)" : ""}`]),
  ]);

  show($("playlist"), playlist);
  if (playlist) {
    renderEntries(info.entries);
    syncPlaylistCount();
  } else {
    $("download").textContent = "Descargar";
    $("download").disabled = false;
  }
  $("use-session").checked = usedSession;
  show($("session-opt"), Boolean(sessionBrowser));
  applyPrefs(heights);

  show($("card"), true);
  setLocked(true);
  syncSiteNote();
  // Search and Paste just disappeared. Landing on the title also makes a screen reader read
  // the result, which otherwise appears without any announcement.
  $("title").focus();
}

function currentChoice() {
  const mode = selectedMode();
  const video = current.kind === "video";
  return {
    mode,
    height: $("height").value || "best",
    audio_format: $("audio-format").value,
    container: $("container").value,
    subtitles: video && mode === "video" && $("subtitles").value ? $("subtitles").value : null,
    audio_lang: video && $("audio-lang").value ? $("audio-lang").value : null,
    name_template: $("name-template").value,
    gentle: $("gentle").checked,
    use_browser_cookies: Boolean(sessionBrowser) && $("use-session").checked,
  };
}

// --- downloads list -------------------------------------------------------------------------

const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)");
const views = new Set(); // every card in the list
// {view, attempt}: cards the server has not taken yet, in order. app_window.py reads its length.
const waiting = [];

// One live region for every download, written only when one starts or ends: several downloads
// at once must not talk over each other once per second.
function announce(text) {
  $("announce").textContent = text;
}

// The big percentage counts up to the target instead of jumping once per poll.
function setPercent(view, target, instant) {
  cancelAnimationFrame(view.tween);
  const to = Math.max(0, Math.min(100, target));
  const from = view.shown;
  const paint = (value) => {
    view.shown = value;
    view.pct.textContent = String(Math.floor(value));
  };
  if (instant || reduceMotion.matches || to === from) {
    paint(to);
    return;
  }
  const start = performance.now();
  const step = (now) => {
    const k = Math.min(1, (now - start) / 700);
    paint(from + (to - from) * k);
    if (k < 1) view.tween = requestAnimationFrame(step);
  };
  view.tween = requestAnimationFrame(step);
}

// `percent` null: something is going on, but nobody knows how much is left.
function setProgress(view, percent, text, detail = "", instant = false) {
  show(view.readout, percent !== null);
  if (percent === null) {
    view.bar.removeAttribute("value");
    setPercent(view, 0, true);
  } else {
    view.bar.value = percent;
    setPercent(view, percent, instant);
  }
  view.status.textContent = text;
  view.detail.textContent = detail;
}

// A problem with one download is told in its card, next to the button that fixes it.
function setNote(view, message) {
  view.note.textContent = message;
  show(view.note, Boolean(message));
}

// "2 en curso, 8 en cola, 3 pendientes", next to Descargar: the list itself may be off screen.
function syncActivity() {
  const count = { running: 0, queued: 0, waiting: 0 };
  for (const view of views) if (!view.ended) count[view.id === null ? "waiting" : view.queued ? "queued" : "running"] += 1;
  const parts = [];
  if (count.running) parts.push(`${count.running} en curso`);
  if (count.queued) parts.push(`${count.queued} en cola`);
  if (count.waiting) parts.push(count.waiting === 1 ? "1 pendiente" : `${count.waiting} pendientes`);
  $("activity").textContent = `Descargas: ${parts.join(", ")}`;
  show($("activity"), parts.length > 0);
}

const TEMPLATE_NAMES = { title_id: "Título [id]", title: "Título", uploader_title: "Autor - Título", date_title: "Fecha Título" };

function describe(choice) {
  const parts = [];
  if (choice.mode === "audio") {
    parts.push("Solo audio", String(choice.audio_format).toUpperCase());
  } else {
    parts.push("Video", choice.height === "best" ? "Mejor calidad" : `${choice.height}p`, String(choice.container).toUpperCase());
    if (choice.subtitles) parts.push(`subtítulos en ${languageLabel(choice.subtitles)}`);
  }
  if (choice.audio_lang) parts.push(`audio en ${languageLabel(choice.audio_lang)}`);
  if (choice.gentle) parts.push("modo suave");
  if (choice.use_browser_cookies) parts.push("con tu sesión");
  return parts.join(" · ");
}

function triggerDownload(jobId) {
  const link = document.createElement("a");
  link.href = `/api/jobs/${jobId}/file`;
  link.download = "";
  document.body.append(link);
  link.click();
  link.remove();
}

// "C:\Users\vos\Downloads\Título [id].mp4" -> "C:\Users\vos\Downloads"
function folderOf(path) {
  const cut = Math.max(path.lastIndexOf("\\"), path.lastIndexOf("/"));
  return cut > 0 ? path.slice(0, cut) : path;
}

// The server saved the file itself: show it in the file manager instead of asking for a copy.
async function revealJob(view) {
  if (view.id === null) return;
  setNote(view, "");
  try {
    await api(`/api/jobs/${view.id}/reveal`, { method: "POST" });
  } catch (error) {
    const gone = error.status === 404 || error.status === 409;
    setNote(view, gone ? "El archivo ya no está en esa carpeta: se movió o se borró." : error.message);
  }
}

// `source` ({referer, title}) travels with the job when the video came from a page's bookmarklet.
function sourceFields(source) {
  const fields = {};
  if (source && validReferer(source.referer)) fields.referer = source.referer;
  if (source && source.title) fields.title = source.title;
  return fields;
}

function addJobView(url, title, choice, source = null) {
  const item = $("job-template").content.firstElementChild.cloneNode(true);
  const part = (name) => item.querySelector(`.${name}`);
  const view = {
    id: null,
    url,
    title,
    choice,
    source,
    attempt: 0, // every (re)start is a new one: late answers of the previous are ignored
    queued: false,
    ended: true,
    item,
    readout: part("pct"),
    pct: part("pct-num"),
    bar: part("bar"),
    status: part("status"),
    detail: part("detail"),
    note: part("job-note"),
    recheck: part("recheck"),
    cancel: part("cancel"),
    retry: part("retry"),
    again: part("again"),
    reveal: part("reveal"),
    remove: part("remove"),
    saved: false,
    shown: 0,
    tween: 0,
  };
  part("job-title").textContent = title;
  part("job-sub").textContent = describe(choice);
  // Several downloads mean several "Cancelar": each button says which one it is.
  view.bar.setAttribute("aria-label", `Progreso de ${title}`);
  view.cancel.setAttribute("aria-label", `Cancelar la descarga de ${title}`);
  view.recheck.setAttribute("aria-label", `Consultar de nuevo la descarga de ${title}`);
  view.retry.setAttribute("aria-label", `Reintentar la descarga de ${title}`);
  view.again.setAttribute("aria-label", `Guardar otra vez ${title}`);
  view.reveal.setAttribute("aria-label", `Abrir la carpeta de ${title}`);
  view.remove.setAttribute("aria-label", `Quitar ${title} de la lista`);
  view.cancel.addEventListener("click", () => cancelJob(view));
  view.recheck.addEventListener("click", () => recheck(view));
  view.retry.addEventListener("click", () => restart(view));
  view.again.addEventListener("click", () => triggerDownload(view.id));
  view.reveal.addEventListener("click", () => revealJob(view));
  view.remove.addEventListener("click", () => removeJobView(view));
  $("jobs").prepend(item); // newest first, next to the card it came from
  views.add(view);
  show($("downloads"), true);
  return view;
}

// (Re)starts a card: it waits in line until the server takes the job.
function enqueue(view) {
  view.attempt += 1;
  view.ended = false;
  view.queued = false;
  view.saved = false;
  view.id = null;
  delete view.item.dataset.job;
  view.item.classList.remove("done", "failed", "warned");
  setNote(view, "");
  show(view.cancel, true);
  show(view.recheck, false);
  show(view.retry, false);
  show(view.again, false);
  show(view.reveal, false);
  show(view.remove, false);
  setProgress(view, 0, "Preparando…", "", true);
  running += 1;
  syncBusy();
  waiting.push({ view, attempt: view.attempt });
  syncActivity();
  pumpQueue();
}

function startJob(url, title, choice, source = null) {
  const view = addJobView(url, title, choice, source);
  enqueue(view);
  return view;
}

function restart(view) {
  enqueue(view);
  if (focusLost()) view.cancel.focus();
}

// Cancelar disappears when a download ends: hand the focus to what is left to do with it.
// A file the server saved is not "downloaded again": it offers the folder instead.
function settle(view, outcome) {
  const saved = outcome === "done" && view.saved;
  show(view.cancel, false);
  show(view.recheck, false);
  show(view.again, outcome === "done" && !saved);
  show(view.reveal, saved);
  show(view.retry, outcome !== "done");
  show(view.remove, true);
  if (focusLost()) (saved ? view.reveal : outcome === "done" ? view.again : view.retry).focus();
}

// Every card ends exactly once, whatever path it took.
function endView(view, outcome, filename = null) {
  if (view.ended) return;
  view.ended = true;
  running -= 1;
  syncBusy();
  syncActivity();
  settle(view, outcome);
  if (outcome !== "cancelled") recordHistory(view, outcome, filename);
  pumpQueue();
}

function failView(view, message) {
  setProgress(view, view.shown, message, "", true); // where it stopped
  view.item.classList.add("failed");
  announce(`Falló la descarga de ${view.title}: ${message}`);
  endView(view, "error");
}

let pumping = false;

function unqueue(entry) {
  const index = waiting.indexOf(entry);
  if (index !== -1) waiting.splice(index, 1);
}

function paintWaiting() {
  waiting.forEach(({ view }, index) => {
    setProgress(view, 0, "Esperando lugar…", `Lugar ${index + 1} de la fila. Empieza cuando termine otra descarga.`, true);
  });
}

// Sends waiting cards to the server in order, until it says the queue is full again.
// A card can be cancelled, and even started again, while its request is on the way.
async function pumpQueue() {
  if (pumping) return;
  pumping = true;
  try {
    while (waiting.length) {
      const entry = waiting[0];
      const { view, attempt } = entry;
      const stale = () => view.ended || view.attempt !== attempt;
      try {
        const payload = { url: view.url, ...sourceFields(view.source), ...view.choice };
        const { job_id: jobId } = await postJson("/api/jobs", payload);
        unqueue(entry);
        if (stale()) {
          api(`/api/jobs/${jobId}`, { method: "DELETE" }).catch(() => {}); // nobody wants the job it created
          continue;
        }
        view.id = jobId;
        view.item.dataset.job = jobId;
        view.queued = true;
        setProgress(view, 0, "En cola…", "", true);
        syncActivity();
        watchJob(view);
      } catch (error) {
        if (stale()) {
          unqueue(entry);
          continue;
        }
        if (error.code === "QUEUE_FULL") {
          paintWaiting();
          break; // a job that ends calls pumpQueue again
        }
        unqueue(entry);
        failView(view, error.message);
      }
    }
  } finally {
    pumping = false;
  }
}

// Another tab can be the one holding the queue: look again now and then.
setInterval(() => {
  if (waiting.length) pumpQueue();
}, 5000);

// The toast is raised by the server (a Windows notification, see app/notify.py): it works in the
// app window and in a browser alike, and the person grants no permission per browser profile.
async function watchJob(view) {
  const jobId = view.id;
  let failures = 0;
  for (;;) {
    let job;
    try {
      job = await api(`/api/jobs/${jobId}`);
      failures = 0;
    } catch (error) {
      if (view.id !== jobId || view.ended) return;
      if (error.status === 404) {
        failView(view, "sifón ya no tiene registro de esta descarga. Fijate si el archivo está en tu carpeta antes de reintentar.");
        return;
      }
      // Not hearing from the server says nothing about the download: it may well be going on.
      if (failures >= RECONNECT_MS.length) {
        setProgress(view, null, "Sin conexión con sifón", "La descarga puede seguir en curso.");
        show(view.recheck, true);
        announce(`Sin conexión con sifón: ${view.title}`);
        return;
      }
      setProgress(view, null, "Reconectando…");
      await sleep(RECONNECT_MS[failures]);
      failures += 1;
      continue;
    }
    if (view.id !== jobId || view.ended) return; // the card was restarted meanwhile
    if (job.status === "error") {
      failView(view, job.error_message || "Falló la descarga.");
      return;
    }
    if (job.status === "cancelled") {
      setProgress(view, 0, "Descarga cancelada", "", true);
      announce(`Descarga cancelada: ${view.title}`);
      endView(view, "cancelled");
      return;
    }
    if (job.status === "done") {
      finishView(view, job);
      return;
    }
    view.queued = job.status === "queued";
    if (job.status === "processing") {
      setProgress(view, null, "Procesando…", "Uniendo o convirtiendo el archivo.");
    } else if (job.status === "downloading") {
      const left = job.eta ? `faltan ${formatDuration(job.eta)}` : "";
      const track = { video: "Descargando el video", audio: "Descargando el audio" }[job.track] || "Descargando";
      setProgress(view, job.percent > 0 ? job.percent : null, track, [formatSpeed(job.speed), left].filter(Boolean).join(" · "));
    } else {
      setProgress(view, 0, "En cola…");
    }
    syncActivity();
    await sleep(1000);
  }
}

const RECONNECT_MS = [1000, 2000, 4000, 8000, 15000];

function recheck(view) {
  show(view.recheck, false);
  if (focusLost()) view.cancel.focus();
  setProgress(view, null, "Reconectando…");
  watchJob(view);
}

const WARNINGS = {
  INCOMPLETE: "El sitio no entregó algunas partes del video.",
  CONTAINER: "Este video no entra en el formato que elegiste sin perder calidad: quedó en el original.",
};

function finishView(view, job) {
  const failed = job.delivery === "failed";
  view.saved = job.saved;
  const incomplete = job.warning === "INCOMPLETE";
  const what = failed ? "Descargado, pero sin guardar" : incomplete ? "Listo, pero puede estar incompleto" : "Listo";
  const until = job.expires_at ? timeFormat.format(job.expires_at * 1000) : "";
  const where = job.saved
    ? `Guardado en ${folderOf(job.path)}.`
    : failed
      ? ""
      : `La copia la guarda tu navegador. sifón conserva el archivo hasta las ${until}.`;
  setProgress(view, 100, `${what}: ${job.filename}`, [WARNINGS[job.warning], where].filter(Boolean).join(" "));
  if (failed) setNote(view, `No se pudo guardar en tu carpeta de descargas. Guardá una copia antes de las ${until}.`);
  view.item.classList.add("done");
  view.item.classList.toggle("warned", failed || Boolean(job.warning));
  view.again.textContent = failed ? "Guardar una copia" : "Guardar otra vez";
  view.again.setAttribute("aria-label", `${view.again.textContent}: ${view.title}`);
  announce(`${what}: ${view.title}`);
  // Only without an output folder is the browser the one that writes the copy.
  if (job.delivery === "temp") triggerDownload(view.id);
  endView(view, "done", job.filename);
  if (!job.saved && job.expires_at) expireLater(view, job.expires_at * 1000 - Date.now());
}

function expireLater(view, delay) {
  const { attempt } = view;
  setTimeout(() => {
    if (view.attempt !== attempt || !views.has(view)) return;
    const hadFocus = document.activeElement === view.again;
    show(view.again, false);
    show(view.retry, true);
    setNote(view, "");
    view.detail.textContent = "El archivo temporal ya se borró.";
    if (hadFocus) view.retry.focus();
  }, Math.max(0, delay));
}

async function cancelJob(view) {
  setNote(view, "");
  if (view.id === null) {
    // Not on the server yet (waiting, or its request is on the way: pumpQueue drops that job).
    unqueue(waiting.find((entry) => entry.view === view));
    setProgress(view, 0, "Descarga cancelada", "", true);
    announce(`Descarga cancelada: ${view.title}`);
    endView(view, "cancelled");
    return;
  }
  view.cancel.disabled = true;
  try {
    await api(`/api/jobs/${view.id}`, { method: "DELETE" });
  } catch (error) {
    setNote(view, `No se pudo cancelar. ${error.message}`);
  } finally {
    view.cancel.disabled = false;
    if (focusLost() && !view.cancel.hidden) view.cancel.focus();
  }
}

function removeJobView(view) {
  // The server drops a finished job together with its file: no need to wait for the TTL.
  if (view.id !== null) api(`/api/jobs/${view.id}`, { method: "DELETE" }).catch(() => {});
  const neighbour = view.item.nextElementSibling || view.item.previousElementSibling;
  cancelAnimationFrame(view.tween);
  view.item.remove();
  views.delete(view);
  if (!$("jobs").children.length) show($("downloads"), false);
  const target = neighbour && neighbour.querySelector("button:not([hidden])");
  (target || ($("card").hidden ? $("url") : $("download"))).focus();
}

// --- history --------------------------------------------------------------------------------
// Off by default. When on, the server keeps finished and failed downloads for the chosen number of
// days; turning it off deletes them.

const MAX_HISTORY = 500;
const DAY_MS = 24 * 60 * 60 * 1000;

function historyOn() {
  return loadPrefs().history === true;
}

function historyDays() {
  const days = Number(loadPrefs().history_days);
  return [7, 30, 90].includes(days) ? days : 30;
}

// Only what this page writes is read back: anything else in storage is dropped.
function cleanChoice(choice) {
  if (!isPlainObject(choice)) return null;
  const text = (value) => (typeof value === "string" && value ? value : null);
  return {
    mode: choice.mode === "audio" ? "audio" : "video",
    height: text(choice.height) || "best",
    audio_format: text(choice.audio_format) || "mp3",
    container: text(choice.container) || "mp4",
    subtitles: text(choice.subtitles),
    audio_lang: text(choice.audio_lang),
    name_template: text(choice.name_template) || "title_id",
    gentle: choice.gentle === true,
    use_browser_cookies: choice.use_browser_cookies === true,
  };
}

function cleanSource(value) {
  if (!isPlainObject(value) || !isLink(value.referer)) return null;
  const title = typeof value.title === "string" && value.title ? value.title.slice(0, 200) : null;
  return { referer: value.referer, title };
}

function cleanHistory(entries) {
  const oldest = Date.now() - historyDays() * DAY_MS;
  let bytes = 2;
  return entries
    .filter((entry) => isPlainObject(entry) && isLink(entry.url) && typeof entry.at === "number" && entry.at >= oldest)
    .map((entry) => ({
      url: entry.url,
      title: typeof entry.title === "string" ? entry.title : entry.url,
      choice: cleanChoice(entry.choice),
      source: cleanSource(entry.source),
      status: entry.status === "error" ? "error" : "done",
      filename: typeof entry.filename === "string" ? entry.filename : null,
      at: entry.at,
    }))
    .filter((entry) => entry.choice !== null)
    .slice(0, MAX_HISTORY)
    .filter((entry) => {
      bytes += new Blob([JSON.stringify(entry)]).size + 1;
      return bytes <= MAX_STATE_BYTES; // newest first: the oldest are the ones that do not fit
    });
}

const sameEntry = (a, b) => a.at === b.at && a.url === b.url;

function recordHistory(view, outcome, filename) {
  if (!historyOn()) return;
  const entry = {
    url: view.url,
    title: view.title,
    choice: view.choice,
    source: view.source,
    status: outcome,
    filename,
    at: Date.now(),
  };
  updateDoc("history", (entries) =>
    historyOn() ? cleanHistory([entry, ...entries.filter((other) => !sameEntry(other, entry))]) : [],
  );
  renderHistory();
}

async function clearHistory(saved) {
  renderHistory();
  announce((await saved) ? "Historial borrado" : "No se pudo borrar el historial");
}

const timeFormat = new Intl.DateTimeFormat("es", { timeStyle: "short" });
const dateFormat = new Intl.DateTimeFormat("es", { dateStyle: "medium", timeStyle: "short" });

function renderHistory() {
  const on = historyOn();
  $("history-on").checked = on;
  show($("history-body"), on);
  $("history-days").value = String(historyDays());
  if (!on) return;
  const entries = cleanHistory(docs.history.value);
  show($("history-empty"), entries.length === 0);
  $("history-list").replaceChildren(
    ...entries.map((entry) => {
      const item = $("history-template").content.firstElementChild.cloneNode(true);
      const link = item.querySelector(".history-link");
      link.href = entry.source ? entry.source.referer : entry.url; // the page, not a bare stream
      link.textContent = entry.title;
      const result = entry.status === "error" ? "falló" : entry.filename || "listo";
      item.querySelector(".job-sub").textContent = [dateFormat.format(entry.at), describe(entry.choice), result].join(" · ");
      const redo = item.querySelector(".redo");
      redo.setAttribute("aria-label", `Bajar de nuevo ${entry.title}`);
      redo.addEventListener("click", () => {
        startJob(entry.url, entry.title, entry.choice, entry.source);
        announce(`Descarga agregada: ${entry.title}`);
      });
      const forget = item.querySelector(".forget");
      forget.setAttribute("aria-label", `Borrar ${entry.title} del historial`);
      forget.addEventListener("click", () => {
        updateDoc("history", (kept) => kept.filter((other) => !sameEntry(other, entry)));
        renderHistory();
        $("history-on").focus();
      });
      return item;
    }),
  );
}

$("history-on").addEventListener("change", () => {
  const on = $("history-on").checked;
  savePrefs({ history: on });
  if (on) {
    renderHistory();
  } else {
    clearHistory(updateDoc("history", () => []));
  }
});

$("history-days").addEventListener("change", () => {
  savePrefs({ history_days: Number($("history-days").value) });
  renderHistory();
});

$("history-clear").addEventListener("click", () => clearHistory(updateDoc("history", () => [])));

$("save-now").addEventListener("click", async () => {
  if (await flushState()) announce("Cambios guardados");
  if (focusLost()) $("history-on").focus();
});

// --- events ---------------------------------------------------------------------------------

// The Referer header only takes a plain, not too long link; anything else is left out.
function validReferer(url) {
  return typeof url === "string" && /^https?:\/\/\S{1,2040}$/i.test(url);
}

function sessionFields(url) {
  const referer = source && validReferer(source.referer) ? { referer: source.referer } : {};
  const site = siteOf(source ? source.referer : url);
  const useSession = Boolean(sessionBrowser) && (forceSession || savedSessionSites().includes(site));
  return { ...referer, use_browser_cookies: useSession };
}

$("url-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  if (locked) return; // Enter in the fixed link must not search again
  dropSearch();
  showError("");
  show($("with-session"), false);
  show($("card"), false);
  setSearching(true);
  // The search keeps what it was started with: the field can change before the answer arrives.
  const id = searchId;
  const from = source;
  const url = $("url").value.trim();
  const session = sessionFields(url);
  forceSession = false;
  syncSiteNote();
  try {
    const info = await postJson("/api/info", { url, ...session });
    if (id === searchId) renderInfo(info, url, from, session.use_browser_cookies);
  } catch (error) {
    if (id !== searchId) return;
    showError(error.message);
    // Private or members-only: the person may well be logged in in their browser.
    if (error.code === "LOGIN_REQUIRED" && sessionBrowser && !session.use_browser_cookies) {
      show($("with-session"), true);
    }
  } finally {
    if (id === searchId) {
      setSearching(false);
      if (focusLost()) $("url").focus(); // the search failed: back to the field to fix the link
    }
  }
});

$("with-session").addEventListener("click", () => {
  forceSession = true;
  $("url-form").requestSubmit();
});

// A new link, typed or pasted, has nothing to do with the running search nor with the page the
// bookmarklet came from.
function linkChanged() {
  dropSearch();
  source = null;
  show($("with-session"), false);
  syncSiteNote();
}

$("url").addEventListener("input", linkChanged);

for (const radio of document.querySelectorAll('input[name="mode"]')) {
  radio.addEventListener("change", syncModeOptions);
}

for (const id of ["subtitles", "audio-lang", "name-template", "gentle", "use-session"]) {
  $(id).addEventListener("change", syncMoreSummary);
}

$("forget-site").addEventListener("click", forgetSite);

$("thumb").addEventListener("error", () => show($("thumb"), false));

$("clear").addEventListener("click", resetToSearch);

$("paste").addEventListener("click", async () => {
  showError("");
  let text = "";
  try {
    text = (await navigator.clipboard.readText()).trim();
  } catch {
    showError("No pude leer el portapapeles. Pegá el enlace con Ctrl+V.");
    return;
  }
  if (!text) {
    showError("El portapapeles está vacío. Copiá un enlace y probá de nuevo.");
    return;
  }
  $("url").value = text;
  linkChanged();
  $("url-form").requestSubmit();
});

// Ctrl+V straight into the field: search right away when it looks like a link.
$("url").addEventListener("paste", () => {
  setTimeout(() => {
    if (isLink($("url").value)) $("url-form").requestSubmit();
  }, 0);
});

$("select-all").addEventListener("click", () => {
  const boxes = [...$("entries").querySelectorAll("input")];
  const all = boxes.every((box) => box.checked);
  for (const box of boxes) box.checked = !all;
  syncPlaylistCount();
});

$("download").addEventListener("click", () => {
  showError("");
  const choice = currentChoice();
  if (current.kind === "playlist") {
    const picked = checkedEntries();
    if (!picked.length) return;
    for (const entry of picked) startJob(entry.url, entry.title, choice);
    announce(`${picked.length} descargas agregadas`);
  } else {
    const title = $("title").textContent;
    startJob(current.url, title, choice, current.source);
    announce(`Descarga agregada: ${title}`);
  }
  rememberChoice(pageUrl(), choice);
});

function applyNotifyPref() {
  $("notify").checked = loadPrefs().notify === true;
}

// The checkbox only records the wish: the server reads it from /api/prefs when a job ends.
$("notify").addEventListener("change", () => {
  showError("");
  savePrefs({ notify: $("notify").checked });
});

// --- from other pages -----------------------------------------------------------------------
// The bookmarklet opens this page with ?url=<the page>&title=<its title>&media=<each video it
// found>. A page lists every resource it loaded, from any domain (Resource Timing), so the HLS/DASH
// manifests and video files the player fetched are there without any extension. Nothing is
// downloaded without a click here.

const BOOKMARKLET =
  `(()=>{const o=${JSON.stringify(location.origin)};const s=new Set(),m=[];` +
  `const k=u=>{if(typeof u=="string"&&/^https?:/i.test(u)&&!s.has(u)){s.add(u);m.push(u)}};` +
  `const r=performance.getEntriesByType("resource").map(e=>e.name);` +
  `r.filter(u=>/\\.(m3u8|mpd)(\\?|$)/i.test(u)).forEach(k);` +
  `document.querySelectorAll("video,audio,source").forEach(v=>k(v.currentSrc||v.src));` +
  `r.filter(u=>/\\.(mp4|webm|mov|m4v)(\\?|$)/i.test(u)).forEach(k);` +
  `const q=new URLSearchParams({url:location.href,title:document.title.slice(0,200)});` +
  `m.slice(0,15).forEach(u=>q.append("media",u));window.open(o+"/?"+q)})()`;

$("bookmarklet").href = `javascript:${BOOKMARKLET}`;

$("bookmarklet").addEventListener("click", (event) => {
  event.preventDefault();
  show($("bookmarklet-hint"), true);
});

function mediaLabel(url) {
  const kind = /\.m3u8(\?|$)/i.test(url) ? "Stream HLS" : /\.mpd(\?|$)/i.test(url) ? "Stream DASH" : "Archivo de video";
  try {
    const parsed = new URL(url);
    const file = decodeURIComponent(parsed.pathname.split("/").pop() || "");
    return [kind, parsed.hostname, file.slice(0, 60)].filter(Boolean).join(" · ");
  } catch {
    return kind;
  }
}

let found = null; // {page, title}: where the bookmarklet's videos came from

function renderSources(page, title, media) {
  found = { page, title };
  const where = title || siteOf(page);
  $("sources-page").textContent = `En «${where}» el botón encontró ${media.length === 1 ? "1 video" : `${media.length} videos`}.`;
  const options = [...media.map((url) => [url, mediaLabel(url)]), [page, "La página completa (que la analice sifón)"]];
  $("source-list").replaceChildren(
    ...options.map(([value, text], index) => {
      const item = document.createElement("li");
      const label = document.createElement("label");
      const radio = document.createElement("input");
      radio.type = "radio";
      radio.name = "source";
      radio.value = value;
      radio.checked = index === 0;
      const span = document.createElement("span");
      span.textContent = text;
      label.title = value;
      label.append(radio, span);
      item.append(label);
      return item;
    }),
  );
  show($("sources"), true);
  $("sources-title").focus();
}

$("use-source").addEventListener("click", () => {
  const chosen = $("source-list").querySelector("input:checked").value;
  source = chosen === found.page ? null : { referer: found.page, title: found.title };
  show($("sources"), false);
  $("url").value = chosen;
  $("url-form").requestSubmit();
});

async function init() {
  await syncState(); // the server's copy first: localStorage alone would be lost on a port change
  applyNotifyPref();
  renderHistory();
  try {
    const health = await api("/api/health");
    sessionBrowser = health.browser_session || null;
    $("where").textContent = health.output_dir ? `Se guarda en ${health.output_dir}.` : "La copia la guarda tu navegador.";
  } catch {
    sessionBrowser = null;
  }
  for (const name of document.querySelectorAll(".session-name")) name.textContent = sessionBrowser || "";

  const params = new URLSearchParams(location.search);
  const incoming = params.get("url");
  if (incoming === null) return;
  window.history.replaceState(null, "", location.pathname); // a reload must not search again
  if (!isLink(incoming)) return;
  const page = incoming.trim();
  const media = params.getAll("media").filter(isLink).map((url) => url.trim()).slice(0, 15);
  const title = (params.get("title") || "").trim().slice(0, 200) || null;
  if (media.length) {
    renderSources(page, title, media);
    return;
  }
  $("url").value = page;
  $("url-form").requestSubmit();
}

init();
