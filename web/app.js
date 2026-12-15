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

// A failed request carries the server's error code (QUEUE_FULL, ...) next to the message.
async function api(path, options) {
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
    throw error;
  }
  return body;
}

function postJson(path, data) {
  return api(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(data),
  });
}

function putJson(path, data) {
  return api(path, {
    method: "PUT",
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
// Kept in this browser only (localStorage) and written only when a download starts: looking at
// the options without downloading changes nothing.

const PREFS_KEY = "sifon.prefs";
const MAX_SITES = 200;

function isPlainObject(value) {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function loadPrefs() {
  try {
    const prefs = JSON.parse(localStorage.getItem(PREFS_KEY));
    if (isPlainObject(prefs)) return prefs;
  } catch {
    // unreadable or blocked storage: start from the defaults
  }
  return {};
}

function savePrefs(changes) {
  const prefs = { ...loadPrefs(), ...changes };
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify(prefs));
  } catch {
    // storage full or disabled: preferences are a convenience, the download goes on
  }
  // The server keeps its own copy: localStorage belongs to the origin, port included.
  putJson("/api/prefs", prefs).catch(() => {});
}

// The server's data folder is where they really live; localStorage stays as the copy that lets
// the page use them before the round trip. A server that has nothing yet (first run, or the
// update that added this) gets what this browser already had, so nothing is lost on the way.
async function syncState() {
  let remotePrefs;
  let remoteHistory;
  try {
    [remotePrefs, remoteHistory] = await Promise.all([api("/api/prefs"), api("/api/history")]);
  } catch {
    return; // an older server without these endpoints: localStorage alone, as before
  }
  if (isPlainObject(remotePrefs) && Object.keys(remotePrefs).length) {
    try {
      localStorage.setItem(PREFS_KEY, JSON.stringify(remotePrefs));
    } catch {
      // blocked storage: the page still works from the server's copy through syncState
    }
  } else {
    const local = loadPrefs();
    if (Object.keys(local).length) putJson("/api/prefs", local).catch(() => {});
  }
  if (Array.isArray(remoteHistory) && remoteHistory.length) {
    try {
      localStorage.setItem(HISTORY_KEY, JSON.stringify(remoteHistory));
    } catch {
      // blocked storage
    }
  } else {
    const local = loadHistory();
    if (local.length) putJson("/api/history", local).catch(() => {});
  }
}

function siteOf(url) {
  try {
    return new URL(url).hostname.toLowerCase().replace(/^www\./, "");
  } catch {
    return "";
  }
}

function savedSites() {
  const sites = loadPrefs().sites;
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
  const changes = { name_template: choice.name_template, gentle: choice.gentle };
  const site = siteOf(url);
  if (site) {
    const sites = { ...savedSites() };
    delete sites[site]; // inserted again at the end: the oldest sites are the first to go
    sites[site] = choice.mode;
    const names = Object.keys(sites);
    for (const name of names.slice(0, Math.max(0, names.length - MAX_SITES))) delete sites[name];
    changes.sites = sites;
  }
  if (site && sessionBrowser) {
    // Sites where the person chose to use their browser session; next time it is used from the search on.
    const sessionSites = savedSessionSites().filter((name) => name !== site);
    if (choice.use_browser_cookies) sessionSites.push(site);
    changes.session_sites = sessionSites.slice(-MAX_SITES);
  }
  if (choice.mode === "audio") {
    changes.audio_format = choice.audio_format;
  } else {
    changes.container = choice.container;
    if (choice.height !== autoHeight) changes.height = choice.height;
  }
  // A language is only remembered when there was a choice to make ("" = none / the default).
  if (!$("subs-opt").hidden) changes.subtitles = choice.subtitles || "";
  if (!$("lang-opt").hidden) changes.audio_lang = choice.audio_lang || "";
  savePrefs(changes);
}

// --- search ---------------------------------------------------------------------------------

const PLAYLIST_HEIGHTS = [2160, 1440, 1080, 720, 480, 360];

let searching = false;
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

function savedSessionSites() {
  const sites = loadPrefs().session_sites;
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
  syncBusy();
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
}

// Once the video is found the link is fixed and the x is the only way to start over.
function setLocked(on) {
  locked = on;
  $("url").readOnly = on;
  $("url-form").classList.toggle("locked", on);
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

function renderInfo(info, url, usedSession) {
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
  applyPrefs(heights);
  show($("session-opt"), Boolean(sessionBrowser));
  $("use-session").checked = usedSession;

  show($("card"), true);
  setLocked(true);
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
const waiting = []; // cards whose job the server could not take yet (QUEUE_FULL), in order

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

function setProgress(view, percent, text, detail = "", instant = false) {
  view.bar.value = percent;
  setPercent(view, percent, instant);
  view.status.textContent = text;
  view.detail.textContent = detail;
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
  try {
    await api(`/api/jobs/${view.id}/reveal`, { method: "POST" });
  } catch (error) {
    showError(error.message);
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
    ended: true,
    item,
    pct: part("pct-num"),
    bar: part("bar"),
    status: part("status"),
    detail: part("detail"),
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
  view.retry.setAttribute("aria-label", `Reintentar la descarga de ${title}`);
  view.again.setAttribute("aria-label", `Guardar otra vez ${title}`);
  view.reveal.setAttribute("aria-label", `Abrir la carpeta de ${title}`);
  view.remove.setAttribute("aria-label", `Quitar ${title} de la lista`);
  view.cancel.addEventListener("click", () => cancelJob(view));
  view.retry.addEventListener("click", () => restart(view));
  view.again.addEventListener("click", () => triggerDownload(view.id));
  view.reveal.addEventListener("click", () => revealJob(view));
  view.remove.addEventListener("click", () => removeJobView(view));
  $("jobs").prepend(item); // newest first, next to the card it came from
  show($("downloads"), true);
  return view;
}

// (Re)starts a card: it waits in line until the server takes the job.
function enqueue(view) {
  view.ended = false;
  view.saved = false;
  view.id = null;
  delete view.item.dataset.job;
  view.item.classList.remove("done", "failed", "warned");
  show(view.cancel, true);
  show(view.retry, false);
  show(view.again, false);
  show(view.reveal, false);
  show(view.remove, false);
  setProgress(view, 0, "Preparando…", "", true);
  running += 1;
  syncBusy();
  waiting.push(view);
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
  settle(view, outcome);
  if (outcome !== "cancelled") recordHistory(view, outcome, filename);
  pumpQueue();
}

function failView(view, message) {
  view.status.textContent = message;
  view.detail.textContent = "";
  view.item.classList.add("failed");
  announce(`Falló la descarga de ${view.title}: ${message}`);
  endView(view, "error");
}

let pumping = false;

function unqueue(view) {
  const index = waiting.indexOf(view);
  if (index !== -1) waiting.splice(index, 1);
}

// Sends waiting cards to the server in order, until it says the queue is full again.
// A card can be cancelled while its request is on the way, so it is taken out by identity.
async function pumpQueue() {
  if (pumping) return;
  pumping = true;
  try {
    while (waiting.length) {
      const view = waiting[0];
      try {
        const payload = { url: view.url, ...sourceFields(view.source), ...view.choice };
        const { job_id: jobId } = await postJson("/api/jobs", payload);
        unqueue(view);
        if (view.ended) {
          // cancelled while the request was on its way: drop the job it created
          api(`/api/jobs/${jobId}`, { method: "DELETE" }).catch(() => {});
          continue;
        }
        view.id = jobId;
        view.item.dataset.job = jobId;
        setProgress(view, 0, "En cola…", "", true);
        watchJob(view);
      } catch (error) {
        if (view.ended) continue; // cancelled meanwhile, already out of the line
        if (error.code === "QUEUE_FULL") {
          setProgress(view, 0, "Esperando lugar…", "Empieza cuando termine otra descarga.", true);
          break; // a job that ends calls pumpQueue again
        }
        unqueue(view);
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
  try {
    for (;;) {
      const job = await api(`/api/jobs/${jobId}`);
      if (view.id !== jobId) return; // the card was restarted meanwhile
      if (job.status === "error") throw new Error(job.error_message || "Falló la descarga.");
      if (job.status === "cancelled") {
        setProgress(view, 0, "Descarga cancelada", "", true);
        announce(`Descarga cancelada: ${view.title}`);
        endView(view, "cancelled");
        return;
      }
      if (job.status === "done") {
        view.saved = Boolean(job.saved);
        if (job.warning === "INCOMPLETE") {
          setProgress(view, 100, `Listo, pero puede estar incompleto: ${job.filename}`);
          view.detail.textContent = "El sitio no entregó algunas partes del video.";
          view.item.classList.add("warned");
          announce(`Listo, pero puede estar incompleto: ${view.title}`);
        } else {
          setProgress(view, 100, `Listo: ${job.filename}`);
          announce(`Listo: ${view.title}`);
        }
        if (view.saved) {
          const folder = `Guardado en ${folderOf(job.path)}`;
          view.detail.textContent = view.detail.textContent ? `${view.detail.textContent} ${folder}.` : `${folder}.`;
        }
        view.item.classList.add("done");
        // With SIFON_OUTPUT_DIR the file is already in a folder of the person's own: the browser
        // has no copy to write.
        if (!job.saved) triggerDownload(jobId);
        endView(view, "done", job.filename);
        return;
      }
      if (job.status === "processing") {
        setProgress(view, 100, "Procesando…");
      } else if (job.status === "downloading") {
        setProgress(view, job.percent, "Descargando", formatSpeed(job.speed));
      } else {
        setProgress(view, 0, "En cola…");
      }
      await sleep(1000);
    }
  } catch (error) {
    if (view.id === jobId) failView(view, error.message);
  }
}

async function cancelJob(view) {
  if (view.id === null) {
    // Not on the server yet (waiting, or its request is on the way: pumpQueue drops that job).
    unqueue(view);
    setProgress(view, 0, "Descarga cancelada", "", true);
    announce(`Descarga cancelada: ${view.title}`);
    endView(view, "cancelled");
    return;
  }
  view.cancel.disabled = true;
  try {
    await api(`/api/jobs/${view.id}`, { method: "DELETE" });
  } catch (error) {
    showError(error.message);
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
  if (!$("jobs").children.length) show($("downloads"), false);
  const target = neighbour && neighbour.querySelector("button:not([hidden])");
  (target || ($("card").hidden ? $("url") : $("download"))).focus();
}

// --- history --------------------------------------------------------------------------------
// Off by default. When on, finished and failed downloads are kept in this browser for the
// chosen number of days; turning it off deletes them.

const HISTORY_KEY = "sifon.history";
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

function loadHistory() {
  let entries = [];
  try {
    entries = JSON.parse(localStorage.getItem(HISTORY_KEY));
  } catch {
    // unreadable: start empty
  }
  if (!Array.isArray(entries)) return [];
  const oldest = Date.now() - historyDays() * DAY_MS;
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
    .filter((entry) => entry.choice !== null);
}

function saveHistory(entries) {
  const kept = entries.slice(0, MAX_HISTORY);
  try {
    if (kept.length) localStorage.setItem(HISTORY_KEY, JSON.stringify(kept));
    else localStorage.removeItem(HISTORY_KEY);
  } catch {
    // storage full or disabled: the history is a convenience
  }
  putJson("/api/history", kept).catch(() => {});
}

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
  saveHistory([entry, ...loadHistory()]);
  renderHistory();
}

const dateFormat = new Intl.DateTimeFormat("es", { dateStyle: "medium", timeStyle: "short" });

function renderHistory() {
  const on = historyOn();
  $("history-on").checked = on;
  show($("history-body"), on);
  $("history-days").value = String(historyDays());
  if (!on) return;
  const entries = loadHistory();
  saveHistory(entries); // drops what expired
  show($("history-empty"), entries.length === 0);
  $("history-list").replaceChildren(
    ...entries.map((entry, index) => {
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
        saveHistory(loadHistory().filter((_, i) => i !== index));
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
  if (!on) {
    saveHistory([]);
    announce("Historial borrado");
  }
  renderHistory();
});

$("history-days").addEventListener("change", () => {
  savePrefs({ history_days: Number($("history-days").value) });
  renderHistory();
});

$("history-clear").addEventListener("click", () => {
  saveHistory([]);
  renderHistory();
  announce("Historial borrado");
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
  showError("");
  show($("with-session"), false);
  show($("card"), false);
  setSearching(true);
  $("fetch").textContent = "Buscando…";
  const url = $("url").value.trim();
  const session = sessionFields(url);
  try {
    renderInfo(await postJson("/api/info", { url, ...session }), url, session.use_browser_cookies);
  } catch (error) {
    showError(error.message);
    // Private or members-only: the person may well be logged in in their browser.
    if (error.code === "LOGIN_REQUIRED" && sessionBrowser && !session.use_browser_cookies) {
      show($("with-session"), true);
    }
  } finally {
    forceSession = false;
    setSearching(false);
    $("fetch").textContent = "Buscar";
    if (focusLost()) $("url").focus(); // the search failed: back to the field to fix the link
  }
});

$("with-session").addEventListener("click", () => {
  forceSession = true;
  $("url-form").requestSubmit();
});

// A link typed by hand has nothing to do with the page the bookmarklet came from.
$("url").addEventListener("input", () => {
  source = null;
  show($("with-session"), false);
});

for (const radio of document.querySelectorAll('input[name="mode"]')) {
  radio.addEventListener("change", syncModeOptions);
}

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
    sessionBrowser = (await api("/api/health")).browser_session || null;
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
