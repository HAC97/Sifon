import contextlib
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn

from app import notify
from app.errors import DownloadFailure, ErrorCode
from app.jobs import JobManager
from app.main import create_app
from app.user_state import StateStore

pytestmark = pytest.mark.e2e
sync_api = pytest.importorskip("playwright.sync_api")

TITLE = "<b>Hola</b> & más 😀"


PLAYLIST = [
    {"url": "https://example.com/p1", "title": "Primero", "duration": 61},
    {"url": "https://example.com/p2", "title": "Segundo", "duration": None},
    {"url": "https://example.com/p3", "title": "Tercero", "duration": 5},
]
HANGING_PLAYLIST = [{"url": f"https://hang.example/h{i}", "title": f"Largo {i}", "duration": 1} for i in (1, 2)]


INFO_SEEN: list[dict] = []  # referer / session asked for by every search


def fake_info(url, referer=None, use_browser_cookies=False):
    INFO_SEEN.append({"url": url, "referer": referer, "use_browser_cookies": use_browser_cookies})
    if "bad" in url:
        raise DownloadFailure(ErrorCode.UNSUPPORTED_SITE)
    if "members" in url and not use_browser_cookies:
        raise DownloadFailure(ErrorCode.LOGIN_REQUIRED)
    last = url.rsplit("/", 1)[-1]
    if last in ("list", "hanglist"):
        entries = PLAYLIST if last == "list" else HANGING_PLAYLIST
        return {"kind": "playlist", "title": "Mi lista", "thumbnail": None, "uploader": "Canal", "heights": [],
                "entries": entries}
    info = {"title": TITLE, "thumbnail": None, "duration": 125, "uploader": "Canal",
            "heights": {"small": [480, 360], "tiny": [240, 144]}.get(last, [1080, 720])}
    if last == "multi":
        info["subtitles"] = [{"code": "es", "name": "Spanish"}, {"code": "en", "name": "English", "automatic": True}]
        info["audio_languages"] = [{"code": "en", "original": True}, {"code": "es"}]
    return info


JOBS_SEEN: list[dict] = []  # options of every job the fake runner started
SESSIONS_SEEN: list[dict] = []  # how each job presented itself: referer, title, browser session
ATTEMPTS: dict[str, int] = {}


def fake_runner(job, on_progress):
    JOBS_SEEN.append({"url": job.url, "height": job.height, "subtitles": job.subtitles,
                      "audio_lang": job.audio_lang, "name_template": job.name_template, "gentle": job.gentle})
    SESSIONS_SEEN.append({"url": job.url, "referer": job.referer, "title": job.title,
                          "use_browser_cookies": job.use_browser_cookies})
    ATTEMPTS[job.url] = ATTEMPTS.get(job.url, 0) + 1
    if "fail" in job.url or ("flaky" in job.url and ATTEMPTS[job.url] == 1):
        raise DownloadFailure(ErrorCode.NETWORK)
    on_progress({"status": "downloading", "downloaded_bytes": 50, "total_bytes": 100, "speed": 1000.0, "eta": 1})
    if "hang" in job.url:  # runs until cancelled: the progress hook raises CANCELLED
        for _ in range(500):
            time.sleep(0.02)
            on_progress({"status": "downloading", "downloaded_bytes": 50, "total_bytes": 100})
        raise DownloadFailure(ErrorCode.NETWORK)
    time.sleep(0.5)
    if "partial" in job.url:
        on_progress({"status": "warning", "warning": "INCOMPLETE"})
    ext = "mp3" if job.mode == "audio" else job.container
    path = job.dir / f"clip.{ext}"
    path.write_bytes(b"data")
    return path


@contextlib.contextmanager
def running_server(tmp_path, app_options=None, notifier=None, **manager_options):
    """A sifón of its own per test: preferences and history live in tmp_path, never in the real profile."""
    JOBS_SEEN.clear()
    SESSIONS_SEEN.clear()
    INFO_SEEN.clear()
    ATTEMPTS.clear()
    store = (app_options or {}).get("state") or StateStore(tmp_path / "ui")
    if notifier is not None:  # wired like create_app does with the real one
        manager_options["on_finish"] = notify.in_background(
            notify.listener(notifier, lambda: store.get("prefs").get("notify") is True)
        )
    manager = JobManager(tmp_path / "jobs", fake_runner, **manager_options)
    app = create_app(manager=manager, info_fetcher=fake_info, url_validator=lambda u: u,
                     **{"profile_finder": lambda: None, "state": store, **(app_options or {})})
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    srv = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()
    deadline = time.time() + 5
    while not srv.started and time.time() < deadline:
        time.sleep(0.05)
    assert srv.started, "uvicorn did not start"
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        srv.should_exit = True
        thread.join(5)
        manager.shutdown()


@pytest.fixture
def server(tmp_path):
    with running_server(tmp_path) as url:
        yield url


@pytest.fixture
def page():
    with sync_api.sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        context = browser.new_context(accept_downloads=True)
        context.set_default_timeout(10000)  # a missing element fails in 10 s, not 30
        yield context.new_page()
        browser.close()


JOB = ".job:first-child"  # the list shows the newest download first


@pytest.mark.parametrize("mode, ext", [("video", "mp4"), ("audio", "mp3")])
def test_paste_url_choose_mode_and_get_the_file(server, page, mode, ext):
    page.goto(server)
    page.fill("#url", "https://example.com/v")
    page.click("#fetch")
    page.wait_for_selector("#card:not([hidden])")

    assert page.inner_text("#title") == TITLE  # shown as text, never parsed as HTML
    assert page.locator("#title b").count() == 0
    assert page.locator("#height option").all_inner_texts() == ["Mejor calidad", "1080p", "720p"]

    if mode == "audio":
        page.check('input[value="audio"]')
        assert page.is_visible("#audio-format")
        assert not page.is_visible("#height") and not page.is_visible("#container")

    with page.expect_download(timeout=10000) as download:
        page.click("#download")
    assert download.value.suggested_filename == f"clip.{ext}"
    assert Path(download.value.path()).read_bytes() == b"data"
    assert "Listo" in page.inner_text(f"{JOB} .status")
    assert page.inner_text(f"{JOB} .job-title") == TITLE
    assert page.locator(f"{JOB} .job-title b").count() == 0


def test_mkv_choice_reaches_the_server_and_names_the_file(server, page):
    search(page, server)
    page.select_option("#container", "mkv")
    with page.expect_download(timeout=10000) as download:
        page.click("#download")
    assert download.value.suggested_filename == "clip.mkv"
    assert "MKV" in page.inner_text(f"{JOB} .job-sub")


def test_unsupported_site_error_is_shown(server, page):
    page.goto(server)
    page.fill("#url", "https://bad.example/v")
    page.click("#fetch")
    page.wait_for_selector("#error:not([hidden])")
    assert "no está soportado" in page.inner_text("#error")
    assert not page.is_visible("#card")


def search(page, server, url="https://example.com/v"):
    page.goto(server)
    page.fill("#url", url)
    page.click("#fetch")
    page.wait_for_selector("#card:not([hidden])")


def test_finished_job_counts_to_100_and_offers_the_file_again(server, page):
    search(page, server)
    assert not page.is_visible("#downloads")
    with page.expect_download(timeout=10000):
        page.click("#download")
    page.wait_for_selector(f"{JOB} .again:not([hidden])")
    page.wait_for_function("document.querySelector('.job .pct-num').textContent === '100'")
    assert "Listo: clip.mp4" in page.inner_text(f"{JOB} .status")
    assert not page.is_visible(f"{JOB} .cancel")

    with page.expect_download(timeout=10000) as again:
        page.click(f"{JOB} .again")
    assert again.value.suggested_filename == "clip.mp4"
    assert Path(again.value.path()).read_bytes() == b"data"


def test_busy_state_lasts_only_while_a_job_runs(server, page):
    search(page, server)
    assert not page.evaluate("document.body.classList.contains('busy')")
    with page.expect_download(timeout=10000):
        page.click("#download")
        assert page.evaluate("document.body.classList.contains('busy')")
    page.wait_for_function("!document.body.classList.contains('busy')")
    assert page.is_enabled("#download") and page.is_enabled("#clear")


def test_paste_button_reads_the_clipboard_and_searches(server, page):
    page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=server)
    page.goto(server)
    page.evaluate("navigator.clipboard.writeText('https://example.com/v')")
    page.click("#paste")
    page.wait_for_selector("#card:not([hidden])")
    assert page.input_value("#url") == "https://example.com/v"


def test_paste_button_explains_what_to_do_when_the_clipboard_is_blocked(server, page):
    page.goto(server)
    # Written as a function body: a bare expression that returns a function would be *called* by evaluate().
    page.evaluate(
        "() => { navigator.clipboard.readText = () => Promise.reject(new DOMException('denied', 'NotAllowedError')); }"
    )
    page.click("#paste")
    page.wait_for_selector("#error:not([hidden])")
    assert "Ctrl+V" in page.inner_text("#error")
    assert not page.is_visible("#card")


def test_paste_button_with_an_empty_clipboard_says_so(server, page):
    page.goto(server)
    page.evaluate("() => { navigator.clipboard.readText = () => Promise.resolve('   '); }")
    page.click("#paste")
    page.wait_for_selector("#error:not([hidden])")
    assert "vacío" in page.inner_text("#error")
    assert not page.is_visible("#card")


PASTE_INTO_FIELD = """(text) => {
    const input = document.getElementById('url');
    input.value = text;
    input.dispatchEvent(new Event('paste'));
}"""


def test_pasting_a_link_into_the_field_searches_right_away(server, page):
    page.goto(server)
    page.evaluate(PASTE_INTO_FIELD, "https://example.com/v")
    page.wait_for_selector("#card:not([hidden])")


def test_pasting_a_link_that_is_not_http_does_not_search(server, page):
    # A valid URL for the browser's own type=url check, so only our handler can stop the search.
    page.goto(server)
    page.evaluate(PASTE_INTO_FIELD, "ftp://example.com/v")
    page.wait_for_timeout(300)  # negative check: give the handler's timer time to (not) fire
    assert not page.is_visible("#card")
    assert not page.is_visible("#error")


def search_another(page, url="https://example.com/other"):
    """Search again on the SAME page (no reload), to prove the page state was really reset."""
    page.fill("#url", url)
    page.click("#fetch")
    page.wait_for_selector("#card:not([hidden])")


def test_url_becomes_fixed_with_a_clear_button_once_the_video_is_found(server, page):
    page.goto(server)
    assert not page.is_visible("#clear")
    assert page.is_visible("#paste") and page.is_visible("#fetch")

    page.fill("#url", "https://example.com/v")
    page.click("#fetch")
    page.wait_for_selector("#card:not([hidden])")

    assert page.eval_on_selector("#url", "e => e.readOnly")
    assert page.is_visible("#clear")
    assert page.get_attribute("#clear", "aria-label")  # it is an icon, so it needs a name
    assert not page.is_visible("#paste") and not page.is_visible("#fetch")

    page.click("#url")
    page.keyboard.type("zzz")
    assert page.input_value("#url") == "https://example.com/v"


def test_enter_in_the_fixed_url_does_not_search_again(server, page):
    info_requests = []
    page.on("request", lambda r: info_requests.append(r.url) if r.url.endswith("/api/info") else None)
    search(page, server)
    assert len(info_requests) == 1

    page.click("#url")
    page.keyboard.press("Enter")
    page.wait_for_timeout(300)  # negative check: a second request would have gone out by now
    assert len(info_requests) == 1
    assert page.is_visible("#card")


def test_clear_button_returns_to_the_search_screen_in_default_mode(server, page):
    search(page, server)
    page.check('input[value="audio"]')
    page.select_option("#audio-format", "opus")
    page.click("#clear")

    assert page.input_value("#url") == ""
    assert not page.eval_on_selector("#url", "e => e.readOnly")
    assert page.evaluate("document.activeElement.id") == "url"
    assert not page.is_visible("#card")
    assert not page.is_visible("#error")
    assert not page.is_visible("#clear")
    assert page.is_visible("#paste") and page.is_visible("#fetch")

    # the next search starts in the default mode (video), not in the audio mode left behind
    search_another(page)
    assert page.is_checked('input[value="video"]')
    assert page.is_visible("#height") and not page.is_visible("#audio-format")
    assert page.input_value("#audio-format") == "mp3"  # the audio format is back to its default too


def test_two_downloads_run_side_by_side_while_the_page_stays_free(server, page):
    search(page, server, "https://hang.example/v")
    page.click("#download")
    page.wait_for_selector(f"{JOB} .cancel:not([hidden])")
    # The first download keeps running and the page is already free for the next video.
    assert page.is_enabled("#download") and page.is_enabled("#clear")

    page.click("#clear")
    assert page.is_visible("#downloads")  # starting over does not touch the list
    search_another(page)
    with page.expect_download(timeout=10000):
        page.click("#download")
    page.wait_for_selector(".job:nth-child(1) .again:not([hidden])")

    assert page.locator(".job").count() == 2
    first = ".job:nth-child(2)"
    assert page.is_visible(f"{first} .cancel")  # still running underneath the finished one
    assert "Descargando" in page.inner_text(f"{first} .status")
    assert page.evaluate("document.body.classList.contains('busy')")

    page.click(f"{first} .cancel")
    page.wait_for_function(
        "document.querySelector('.job:nth-child(2) .status').textContent.includes('cancelada')"
    )
    page.wait_for_function("!document.body.classList.contains('busy')")


def test_each_cancel_button_names_its_download(server, page):
    search(page, server, "https://hang.example/v")
    page.click("#download")
    page.wait_for_selector(f"{JOB} .cancel:not([hidden])")
    assert page.get_attribute(f"{JOB} .cancel", "aria-label") == f"Cancelar la descarga de {TITLE}"
    assert TITLE in page.inner_text("#announce")
    page.click(f"{JOB} .cancel")
    page.wait_for_selector(f"{JOB} .remove:not([hidden])")


def test_a_failed_download_stays_in_its_card_and_can_be_removed(server, page):
    search(page, server, "https://fail.example/v")
    page.click("#download")
    page.wait_for_selector(f"{JOB}.failed")
    assert page.inner_text(f"{JOB} .status").startswith("Falló la conexión con el sitio")
    assert not page.is_visible("#error")  # the error belongs to that download, not to the page
    assert not page.is_visible(f"{JOB} .again")
    assert page.is_visible(f"{JOB} .retry")
    assert page.is_visible("#card") and page.is_enabled("#clear")

    page.click(f"{JOB} .remove")
    assert page.locator(".job").count() == 0
    assert not page.is_visible("#downloads")


def test_cancel_button_stops_a_running_download(server, page):
    search(page, server, "https://hang.example/v")
    page.click("#download")
    page.wait_for_selector(f"{JOB} .cancel:not([hidden])")
    page.click(f"{JOB} .cancel")
    page.wait_for_function("document.querySelector('.job .status').textContent.includes('cancelada')")
    assert not page.is_visible(f"{JOB} .cancel")
    assert not page.is_visible(f"{JOB} .again")  # there is no file to offer again
    assert page.is_visible(f"{JOB} .remove") and page.is_visible(f"{JOB} .retry")
    assert not page.is_visible("#error")


# --- remembered choices -------------------------------------------------------------------------


def download_and_wait(page):
    with page.expect_download(timeout=10000):
        page.click("#download")
    page.wait_for_selector(f"{JOB} .again:not([hidden])")


def test_video_choices_are_preselected_for_the_next_video(server, page):
    search(page, server)
    assert page.input_value("#height") == "best" and page.input_value("#container") == "mp4"
    page.select_option("#height", "720")
    page.select_option("#container", "mkv")
    download_and_wait(page)

    page.click("#clear")
    search_another(page)
    assert page.input_value("#height") == "720"
    assert page.input_value("#container") == "mkv"


def test_a_lower_quality_video_does_not_overwrite_the_preferred_one(server, page):
    search(page, server)
    page.select_option("#height", "720")
    download_and_wait(page)

    page.click("#clear")
    search_another(page, "https://example.com/small")  # only 480p and 360p
    assert page.input_value("#height") == "480"  # the closest below 720
    download_and_wait(page)  # left as it was picked

    page.click("#clear")
    search_another(page)
    assert page.input_value("#height") == "720"

    # Old or small videos only have 144p and 240p: those work too, picked below the preference.
    page.click("#clear")
    search_another(page, "https://example.com/tiny")
    assert page.input_value("#height") == "240"
    download_and_wait(page)
    assert JOBS_SEEN[-1]["height"] == "240"


def test_audio_is_remembered_per_site(server, page):
    search(page, server)
    page.check('input[value="audio"]')
    page.select_option("#audio-format", "opus")
    download_and_wait(page)

    page.click("#clear")
    search_another(page, "https://www.example.com/other")  # same site, with www
    assert page.is_checked('input[value="audio"]')
    assert page.input_value("#audio-format") == "opus"
    assert not page.is_visible("#height")

    page.click("#clear")
    search_another(page, "https://another.example/v")
    assert page.is_checked('input[value="video"]')


def test_choices_are_not_remembered_without_a_download(server, page):
    search(page, server)
    page.select_option("#height", "720")
    page.check('input[value="audio"]')
    page.click("#clear")
    search_another(page)
    assert page.is_checked('input[value="video"]')
    assert page.input_value("#height") == "best"


def test_broken_saved_preferences_fall_back_to_the_defaults(server, page):
    page.goto(server)
    page.evaluate("localStorage.setItem('sifon.prefs', '{not json')")  # left by an older version
    search(page, server)
    assert page.is_checked('input[value="video"]') and page.input_value("#height") == "best"
    page.request.put(f"{server}/api/prefs", data={"sites": 5, "height": "x", "container": "avi"})
    search(page, server)
    assert page.input_value("#height") == "best" and page.input_value("#container") == "mp4"


# --- notification when a download ends ------------------------------------------------------------


def saved(page, name):
    """Waits for the PUT of a document that the action inside the `with` sets off."""
    return page.expect_response(lambda res: res.url.endswith(f"/api/{name}") and res.request.method == "PUT" and res.ok)


def test_the_server_notifies_only_when_asked_and_never_on_cancel(tmp_path, page):
    told = []
    with running_server(tmp_path, notifier=lambda job: told.append((job.status, job.url))) as server:
        search(page, server)
        download_and_wait(page)
        with saved(page, "prefs"):
            page.check("#notify")
        page.reload()
        page.wait_for_function("document.getElementById('notify').checked")  # the choice survives a reload

        search(page, server, "https://fail.example/v")
        page.click("#download")
        page.wait_for_selector(f"{JOB}.failed")
        page.click("#clear")
        search_another(page, "https://hang.example/v")
        page.click("#download")
        page.wait_for_selector(f"{JOB} .cancel:not([hidden])")
        page.click(f"{JOB} .cancel")
        page.wait_for_selector(f"{JOB} .remove:not([hidden])")
        page.click("#clear")
        search_another(page)
        download_and_wait(page)
        page.wait_for_timeout(200)  # the notice goes out in a thread of its own
    assert [entry for entry in told if entry[0] != "cancelled"] == [
        ("error", "https://fail.example/v"), ("done", "https://example.com/other")
    ]
    assert all(notify.toast_for(type("J", (), {"status": status})) is None for status, _ in told if status == "cancelled")


# --- where the file ends up -----------------------------------------------------------------------


def test_a_saved_file_offers_its_folder_and_says_so_in_its_card_when_it_is_gone(tmp_path, page):
    shown = []
    with running_server(tmp_path, app_options={"revealer": shown.append}, output_dir=tmp_path / "out") as server:
        search(page, server)
        assert str(tmp_path / "out") in page.text_content("#where")
        page.click("#download")
        page.wait_for_selector(f"{JOB} .reveal:not([hidden])")
        assert not page.is_visible(f"{JOB} .again")
        assert str(tmp_path / "out") in page.inner_text(f"{JOB} .detail")
        with page.expect_response("**/reveal"):
            page.click(f"{JOB} .reveal")
        assert shown == [tmp_path / "out" / "clip.mp4"]

        (tmp_path / "out" / "clip.mp4").unlink()
        page.click(f"{JOB} .reveal")
        page.wait_for_selector(f"{JOB} .job-note:not([hidden])")
        assert "ya no está" in page.inner_text(f"{JOB} .job-note")
        assert not page.is_visible("#error")


def test_a_file_that_could_not_be_saved_asks_for_a_copy_and_expires(tmp_path, page):
    (tmp_path / "blocked").write_bytes(b"")
    with running_server(tmp_path, output_dir=tmp_path / "blocked", ttl_seconds=4) as server:
        search(page, server)
        page.click("#download")
        page.wait_for_selector(f"{JOB} .again:not([hidden])")
        assert "sin guardar" in page.inner_text(f"{JOB} .status")
        assert "No se pudo guardar" in page.inner_text(f"{JOB} .job-note")
        with page.expect_download() as copy:
            page.click(f"{JOB} .again")
        assert Path(copy.value.path()).read_bytes() == b"data"
        page.wait_for_selector(f"{JOB} .again", state="hidden")
        assert "ya se borró" in page.inner_text(f"{JOB} .detail")


# --- late answers and a server that stops answering -------------------------------------------------

# Holds the answers of the requests that match until the test lets them go.
HOLD = """([path, method]) => {
    const real = window.fetch;
    window.held = [];
    window.fetch = (url, options = {}) => {
        const answer = real(url, options);
        if (!String(url).endsWith(path) || (options.method || "GET") !== method) return answer;
        return new Promise((resolve) => window.held.push(() => resolve(answer)));
    };
}"""


def test_the_answer_to_a_replaced_link_is_ignored(server, page):
    page.goto(picker_url(server))
    page.evaluate(HOLD, ["/api/info", "POST"])
    page.click("#use-source")  # A: comes from another page, with its title and referer
    page.fill("#url", "https://example.com/small")
    assert page.is_enabled("#fetch")
    page.click("#fetch")
    page.wait_for_function("window.held.length === 2")
    page.evaluate("window.held[1]()")
    page.wait_for_selector("#card:not([hidden])")
    page.evaluate("window.held[0]()")
    page.wait_for_timeout(200)
    assert page.input_value("#url") == "https://example.com/small"
    assert page.inner_text("#title") == TITLE
    download_and_wait(page)
    assert SESSIONS_SEEN[-1]["url"] == "https://example.com/small" and SESSIONS_SEEN[-1]["referer"] is None


def test_editing_the_link_during_a_search_drops_it(server, page):
    page.goto(server)
    page.evaluate(HOLD, ["/api/info", "POST"])
    page.fill("#url", "https://example.com/v")
    page.click("#fetch")
    page.fill("#url", "https://example.com/other")
    page.evaluate("window.held[0]()")
    page.wait_for_timeout(200)
    assert not page.is_visible("#card") and page.inner_text("#fetch") == "Buscar"


def test_retrying_before_the_first_request_answers_starts_a_second_job(server, page):
    search(page, server, "https://hang.example/v")
    page.evaluate(HOLD, ["/api/jobs", "POST"])
    page.click("#download")
    page.wait_for_function("window.held.length === 1")
    page.click(f"{JOB} .cancel")
    page.click(f"{JOB} .retry")
    page.evaluate("window.held[0]()")
    page.wait_for_function("window.held.length === 2")
    assert page.get_attribute(JOB, "data-job") is None  # not tied to the first job
    page.evaluate("window.held[1]()")
    page.wait_for_function("document.querySelector('.job').dataset.job")
    page.wait_for_function("document.querySelector('.job .status').textContent.includes('Descargando')")
    page.click(f"{JOB} .cancel")
    page.wait_for_function("!document.body.classList.contains('busy')")
    assert page.evaluate("running") == 0


def test_losing_the_server_for_a_moment_is_not_a_failed_download(server, page):
    search(page, server)
    failures = []

    def flaky(route):
        if route.request.method == "GET" and len(failures) < 2:
            failures.append(1)
            route.abort()
        else:
            route.continue_()

    page.route("**/api/jobs/*", flaky)
    with page.expect_download():
        page.click("#download")
        page.wait_for_function("document.querySelector('.job .status').textContent.includes('Reconectando')")
    page.wait_for_selector(f"{JOB} .again:not([hidden])")
    assert len(JOBS_SEEN) == 1 and page.locator(".job").count() == 1


def test_after_giving_up_the_download_can_be_checked_again(server, page):
    search(page, server)
    page.evaluate("RECONNECT_MS.length = 1")
    page.route("**/api/jobs/*", lambda route: route.abort())
    page.click("#download")
    page.wait_for_selector(f"{JOB} .recheck:not([hidden])")
    assert "puede seguir" in page.inner_text(f"{JOB} .detail") and not page.is_visible(f"{JOB} .retry")
    page.unroute("**/api/jobs/*")
    with page.expect_download():
        page.click(f"{JOB} .recheck")
    page.wait_for_selector(f"{JOB} .again:not([hidden])")
    assert len(JOBS_SEEN) == 1


# --- layout ---------------------------------------------------------------------------------------


@pytest.mark.parametrize("width, height", [(1084, 740), (744, 500)])  # the initial and the smallest window, inside
def test_the_result_and_its_button_fit_in_the_window(server, page, width, height):
    page.set_viewport_size({"width": width, "height": height})
    search(page, server)
    page.evaluate("show($('thumb'), true)")
    for selector in ("#title", ".seg", "#height", "#download"):
        box = page.locator(selector).bounding_box()
        assert box["y"] >= 0 and box["y"] + box["height"] <= height, selector


def test_long_names_do_not_widen_a_narrow_page(tmp_path, page):
    page.set_viewport_size({"width": 360, "height": 740})
    with running_server(tmp_path, output_dir=tmp_path / ("x" * 200)) as server:
        search(page, server, "https://example.com/multi")
        page.click("#more summary")
        page.click("#download")
        page.wait_for_selector(f"{JOB} .reveal:not([hidden])")
        assert page.evaluate("document.documentElement.scrollWidth") <= 360
        card = page.locator("#card").bounding_box()
        for selector in ("#download", "#container", "#more", f"{JOB} .detail"):
            box = page.locator(selector).bounding_box()
            assert box["x"] + box["width"] <= card["x"] + card["width"], selector


def test_the_activity_next_to_the_button_counts_every_stage(tmp_path, page):
    with running_server(tmp_path, max_workers=1, max_queue=1) as server:
        search(page, server, "https://example.com/hanglist")
        page.click("#download")
        page.wait_for_function("document.getElementById('activity').textContent === 'Descargas: 1 en curso, 1 pendiente'")
        assert "Lugar 1" in page.inner_text(".job:nth-child(1) .detail")
        page.click(".job:nth-child(1) .cancel")
        page.click(".job:nth-child(2) .cancel")
        page.wait_for_selector("#activity", state="hidden")


# --- keyboard focus, screen-reader announcement and high contrast (antislop audit 001) ---------


def active_id(page):
    return page.evaluate("document.activeElement.id")


def active_class(page):
    return page.evaluate("document.activeElement.className")


def test_focus_moves_to_the_title_when_the_video_is_found(server, page):
    search(page, server)  # clicked Buscar, which then disappears
    assert active_id(page) == "title"
    assert page.get_attribute("#card", "aria-label")  # the region the title sits in has a name


def test_focus_returns_to_the_field_when_the_search_fails(server, page):
    page.goto(server)
    page.fill("#url", "https://bad.example/v")
    page.click("#fetch")
    page.wait_for_selector("#error:not([hidden])")
    assert active_id(page) == "url"


def test_focus_stays_on_download_and_follows_a_cancel_with_the_keyboard(server, page):
    search(page, server, "https://hang.example/v")
    page.focus("#download")
    page.keyboard.press("Enter")
    page.wait_for_selector(f"{JOB} .cancel:not([hidden])")
    assert active_id(page) == "download"  # ready for the next download

    page.focus(f"{JOB} .cancel")
    page.keyboard.press("Enter")  # cancel with the keyboard alone
    page.wait_for_function("document.querySelector('.job .status').textContent.includes('cancelada')")
    assert "retry" in active_class(page)  # Cancelar vanished: Reintentar is next to where it was

    page.keyboard.press("Tab")  # Quitar
    page.keyboard.press("Enter")
    assert page.locator(".job").count() == 0
    assert active_id(page) == "download"


def test_focus_lands_on_save_again_when_the_cancel_it_was_on_ends(server, page):
    search(page, server)
    with page.expect_download(timeout=10000):
        page.click("#download")
        page.focus(f"{JOB} .cancel")
    page.wait_for_selector(f"{JOB} .again:not([hidden])")
    assert "again" in active_class(page)


def test_the_fixed_link_shows_a_focus_ring_when_it_has_the_focus(server, page):
    search(page, server)
    assert page.eval_on_selector("#url", "e => e.readOnly")
    page.focus("#url")
    page.wait_for_timeout(400)  # the border colour eases over 0.15 s: read it after it settled
    # outline:none on the input is only acceptable because the bar around it draws the ring
    assert page.eval_on_selector("#url-form", "e => getComputedStyle(e).boxShadow") != "none"
    accent = page.evaluate("getComputedStyle(document.documentElement).getPropertyValue('--accent').trim()")
    ring = page.eval_on_selector("#url-form", "e => getComputedStyle(e).borderTopColor")
    assert ring == page.evaluate("(c) => { const e = document.createElement('i'); e.style.color = c; "
                                 "document.body.append(e); const v = getComputedStyle(e).color; e.remove(); return v; }",
                                 accent)


def test_the_selected_mode_has_a_cue_that_is_not_only_a_shade_of_grey(server, page):
    search(page, server)
    selected = "label:has(input:checked) span"
    plain = "label:has(input:not(:checked)) span"
    assert "inset" in page.eval_on_selector(f".seg {selected}", "e => getComputedStyle(e).boxShadow")
    assert page.eval_on_selector(f".seg {plain}", "e => getComputedStyle(e).boxShadow") == "none"


@pytest.mark.parametrize("scheme", ["light", "dark"])
def test_high_contrast_mode_keeps_focus_and_selection_visible(server, page, scheme):
    page.emulate_media(forced_colors="active", color_scheme=scheme)
    search(page, server)
    page.focus("#url")
    outline = page.eval_on_selector("#url-form", "e => { const s = getComputedStyle(e); return [s.outlineStyle, s.outlineWidth]; }")
    assert outline == ["solid", "3px"]
    selected = page.eval_on_selector(".seg label:has(input:checked) span",
                                     "e => { const s = getComputedStyle(e); return [s.outlineStyle, s.outlineWidth]; }")
    assert selected == ["solid", "2px"]
    page.check('input[value="audio"]')
    page.keyboard.press("Tab")  # leave the radio group, then come back to it with the keyboard
    page.keyboard.press("Shift+Tab")
    focused = page.eval_on_selector(".seg label:has(input:checked) span",
                                    "e => { const s = getComputedStyle(e); return [s.outlineStyle, s.outlineWidth]; }")
    assert focused == ["solid", "3px"]


# --- playlists and the local queue ----------------------------------------------------------------


def test_a_playlist_lists_its_videos_and_downloads_the_chosen_ones(server, page):
    search(page, server, "https://example.com/list")
    assert page.get_attribute("#card", "aria-label") == "Lista encontrada"
    assert page.locator("#entries li").all_inner_texts() == ["Primero\n1:01", "Segundo", "Tercero\n0:05"]
    assert "3 de 3" in page.inner_text("#playlist-count")
    assert page.inner_text("#download") == "Descargar 3 videos"
    assert not page.is_visible("#subs-opt") and not page.is_visible("#lang-opt")

    page.locator("#entries input").nth(1).uncheck()
    assert page.inner_text("#download") == "Descargar 2 videos"
    page.click("#select-all")  # not all were chosen: chooses all
    assert page.locator("#entries input:checked").count() == 3
    page.click("#select-all")
    assert page.is_disabled("#download")
    page.locator("#entries input").nth(0).check()
    page.locator("#entries input").nth(2).check()

    page.select_option("#height", "720")
    page.click("#download")
    page.wait_for_function("document.querySelectorAll('.job .again:not([hidden])').length === 2")
    assert sorted(page.locator(".job .job-title").all_inner_texts()) == ["Primero", "Tercero"]
    assert sorted(job["url"] for job in JOBS_SEEN) == ["https://example.com/p1", "https://example.com/p3"]
    assert {job["height"] for job in JOBS_SEEN} == {"720"}


def test_downloads_beyond_the_server_queue_wait_their_turn(tmp_path, page):
    with running_server(tmp_path, max_workers=1, max_queue=1) as server:
        search(page, server, "https://example.com/hanglist")
        page.click("#download")
        second, first = ".job:nth-child(1)", ".job:nth-child(2)"
        page.wait_for_function(
            "document.querySelector('.job:nth-child(1) .status').textContent.includes('Esperando lugar')"
        )
        assert "Descargando" in page.inner_text(f"{first} .status") or "En cola" in page.inner_text(f"{first} .status")

        page.click(f"{first} .cancel")  # frees the server's only place
        page.wait_for_function(
            "document.querySelector('.job:nth-child(1) .status').textContent.includes('Descargando')"
        )
        page.click(f"{second} .cancel")
        page.wait_for_function("!document.body.classList.contains('busy')")


def test_cancelling_a_waiting_download_never_reaches_the_server(tmp_path, page):
    with running_server(tmp_path, max_workers=1, max_queue=1) as server:
        search(page, server, "https://example.com/hanglist")
        page.click("#download")
        page.wait_for_function(
            "document.querySelector('.job:nth-child(1) .status').textContent.includes('Esperando lugar')"
        )
        page.click(".job:nth-child(1) .cancel")
        assert "cancelada" in page.inner_text(".job:nth-child(1) .status")
        page.click(".job:nth-child(2) .cancel")
        page.wait_for_function("!document.body.classList.contains('busy')")
        assert [job["url"] for job in JOBS_SEEN] == ["https://hang.example/h1"]


# --- retry, incomplete files ----------------------------------------------------------------------


def test_retry_runs_a_failed_download_again_in_the_same_card(server, page):
    search(page, server, "https://flaky.example/v")
    page.click("#download")
    page.wait_for_selector(f"{JOB}.failed")
    with page.expect_download(timeout=10000):
        page.click(f"{JOB} .retry")
    page.wait_for_selector(f"{JOB} .again:not([hidden])")
    assert page.locator(".job").count() == 1
    assert "failed" not in page.get_attribute(JOB, "class")
    assert ATTEMPTS["https://flaky.example/v"] == 2


def test_an_incomplete_file_is_delivered_with_a_warning(server, page):
    search(page, server, "https://partial.example/v")
    with page.expect_download(timeout=10000):
        page.click("#download")
    page.wait_for_selector(f"{JOB}.warned")
    assert "incompleto" in page.inner_text(f"{JOB} .status")
    assert "no entregó" in page.inner_text(f"{JOB} .detail")


# --- more options ---------------------------------------------------------------------------------


def test_subtitles_and_audio_language_are_offered_and_sent(server, page):
    search(page, server, "https://example.com/multi")
    page.click("#more summary")
    assert page.locator("#subtitles option").all_inner_texts() == ["Sin subtítulos", "español", "inglés (automáticos)"]
    assert page.locator("#audio-lang option").all_inner_texts() == ["Original", "inglés (original)", "español"]
    page.select_option("#subtitles", "es")
    page.select_option("#audio-lang", "es")
    page.select_option("#name-template", "uploader_title")
    page.check("#gentle")
    download_and_wait(page)
    assert JOBS_SEEN[-1] == {"url": "https://example.com/multi", "height": "best", "subtitles": "es",
                             "audio_lang": "es", "name_template": "uploader_title", "gentle": True}
    assert "subtítulos en español" in page.inner_text(f"{JOB} .job-sub")

    page.click("#clear")
    search_another(page, "https://example.com/multi")  # all of it is remembered
    assert page.input_value("#subtitles") == "es" and page.input_value("#audio-lang") == "es"
    assert page.input_value("#name-template") == "uploader_title" and page.is_checked("#gentle")


def test_track_choices_hide_when_there_is_nothing_to_choose(server, page):
    search(page, server)  # no subtitles, no other audio languages
    page.click("#more summary")
    assert not page.is_visible("#subs-opt") and not page.is_visible("#lang-opt")
    assert page.is_visible("#name-template") and page.is_visible("#gentle")
    download_and_wait(page)
    assert JOBS_SEEN[-1]["subtitles"] is None and JOBS_SEEN[-1]["audio_lang"] is None


def test_subtitles_are_not_offered_for_audio_only(server, page):
    search(page, server, "https://example.com/multi")
    page.click("#more summary")
    page.select_option("#subtitles", "es")
    page.check('input[value="audio"]')
    assert not page.is_visible("#subs-opt") and page.is_visible("#lang-opt")
    download_and_wait(page)
    assert JOBS_SEEN[-1]["subtitles"] is None


# --- history --------------------------------------------------------------------------------------


def test_history_is_off_until_turned_on(server, page):
    search(page, server)
    download_and_wait(page)
    assert page.request.get(f"{server}/api/history").json() == []
    assert not page.is_visible("#history-body")


def test_history_keeps_downloads_and_offers_them_again(server, page):
    page.goto(server)
    with saved(page, "prefs"):
        page.check("#history-on")
    assert page.is_visible("#history-empty")
    search(page, server)  # reload: the setting survives
    assert page.is_checked("#history-on")
    with saved(page, "history"):
        download_and_wait(page)
    page.wait_for_selector(".history-item")
    assert page.get_attribute(".history-link", "href") == "https://example.com/v"
    assert page.inner_text(".history-link") == TITLE
    assert "clip.mp4" in page.inner_text(".history-item .job-sub")

    page.reload()
    with page.expect_download(timeout=10000):
        page.click(".history-item .redo")
    page.wait_for_selector(f"{JOB} .again:not([hidden])")
    assert page.locator(".history-item").count() == 2

    page.click(".history-item .forget")
    assert page.locator(".history-item").count() == 1
    page.uncheck("#history-on")  # turning it off deletes it
    page.wait_for_function("document.getElementById('announce').textContent === 'Historial borrado'")
    assert page.request.get(f"{server}/api/history").json() == []
    assert not page.is_visible("#history-body")


def test_history_forgets_old_entries_and_ignores_tampered_ones(server, page):
    page.goto(server)
    page.evaluate("""() => {
        const day = 24 * 60 * 60 * 1000;
        localStorage.setItem('sifon.prefs', JSON.stringify({history: true, history_days: 7}));
        localStorage.setItem('sifon.history', JSON.stringify([
            {url: 'https://example.com/new', title: 'nuevo', choice: {mode: 'audio'}, status: 'done', at: Date.now() - day},
            {url: 'https://example.com/old', title: 'viejo', choice: {mode: 'audio'}, status: 'done', at: Date.now() - 8 * day},
            {url: 'javascript:alert(1)', title: 'malo', choice: {}, status: 'done', at: Date.now()},
            'basura',
        ]));
    }""")
    # What an older version left in the browser moves to the server, once.
    page.reload()
    page.wait_for_selector(".history-link")
    assert page.locator(".history-link").all_inner_texts() == ["nuevo"]
    assert [entry["title"] for entry in page.request.get(f"{server}/api/history").json()] == ["nuevo"]
    assert page.evaluate("localStorage.length") == 0


OLD_COPY = """() => {
    localStorage.setItem('sifon.prefs', JSON.stringify({history: true}));
    localStorage.setItem('sifon.history', JSON.stringify([
        {url: 'https://example.com/ghost', title: 'fantasma', choice: {mode: 'audio'}, status: 'done', at: Date.now()}]));
}"""


def test_a_deleted_history_does_not_come_back_from_another_window(server, page):
    page.goto(server)
    with saved(page, "prefs"):
        page.check("#history-on")
    other = page.context.browser.new_context().new_page()
    other.goto(server)
    other.wait_for_function("document.getElementById('history-on').checked")
    other.evaluate(OLD_COPY)

    page.uncheck("#history-on")
    page.wait_for_function("document.getElementById('announce').textContent === 'Historial borrado'")
    # The other window still believes the history is on: what it records must not be kept.
    other.evaluate("recordHistory({url: 'https://example.com/x', title: 'x', choice: currentChoiceStub, source: null}, 'done', null)"
                   .replace("currentChoiceStub", "{mode: 'audio'}"))
    other.wait_for_function("!document.getElementById('history-on').checked")
    other.reload()
    other.wait_for_load_state("networkidle")
    assert page.request.get(f"{server}/api/history").json() == []
    with saved(page, "prefs"):
        page.check("#history-on")
    other.evaluate(OLD_COPY)
    other.reload()
    other.wait_for_load_state("networkidle")
    assert page.request.get(f"{server}/api/history").json() == []


def test_two_windows_add_to_the_same_history(server, page):
    page.goto(server)
    with saved(page, "prefs"):
        page.check("#history-on")
    other = page.context.new_page()
    other.goto(server)
    other.wait_for_function("document.getElementById('history-on').checked")
    record = "(name) => { recordHistory({url: 'https://example.com/' + name, title: name, choice: {mode: 'audio'}, source: null}, 'done', null); return writing; }"
    assert page.evaluate(record, "a") is True
    assert other.evaluate(record, "b") is True
    assert sorted(entry["title"] for entry in page.request.get(f"{server}/api/history").json()) == ["a", "b"]


def test_what_could_not_be_saved_is_said_and_can_be_saved_later(server, page):
    page.goto(server)
    page.wait_for_load_state("networkidle")
    page.route("**/api/prefs", lambda route: route.fulfill(status=503, body="{}"))
    page.check("#history-on")
    page.wait_for_selector("#unsaved:not([hidden])")
    page.unroute("**/api/prefs")
    page.click("#save-now")
    page.wait_for_selector("#unsaved", state="hidden")
    assert page.request.get(f"{server}/api/prefs").json()["history"] is True


def test_the_page_works_without_browser_storage(server, page):
    page.add_init_script("Object.defineProperty(window, 'localStorage', { get() { throw new Error('blocked'); } });")
    page.goto(server)
    with saved(page, "prefs"):
        page.check("#history-on")
    page.reload()
    page.wait_for_function("document.getElementById('history-on').checked")

# --- from other pages -----------------------------------------------------------------------------


def test_a_link_in_the_address_is_searched_but_not_downloaded(server, page):
    page.goto(f"{server}/?url=https%3A%2F%2Fexample.com%2Fv")
    page.wait_for_selector("#card:not([hidden])")
    assert page.input_value("#url") == "https://example.com/v"
    assert page.evaluate("location.search") == ""  # a reload does not search again
    page.wait_for_timeout(300)
    assert page.locator(".job").count() == 0 and JOBS_SEEN == []


def test_a_non_web_link_in_the_address_is_ignored(server, page):
    page.goto(f"{server}/?url=javascript%3Aalert(1)")
    page.wait_for_timeout(300)
    assert not page.is_visible("#card") and page.input_value("#url") == ""


def test_the_bookmarklet_points_at_this_sifon(server, page):
    page.goto(server)
    page.click(".send summary")
    href = page.get_attribute("#bookmarklet", "href")
    assert href.startswith("javascript:") and f'"{server}"' in href
    assert "%" not in href and "#" not in href  # browsers would decode or cut a bookmarklet there
    page.click("#bookmarklet")  # on this page it only explains how to use it
    assert page.is_visible("#bookmarklet-hint")
    assert page.url.rstrip("/") == server


# A page with a player: it loads an HLS manifest from another domain and has a <video> file.
VIDEO_PAGE = """<!doctype html><meta charset="utf-8"><title>Mi página de video</title>
<video src="https://cdn.example/clips/file.mp4"></video>
<script>window.loaded = fetch("https://cdn.example/live/master.m3u8?token=abc").then(r => r.text());</script>"""


def serve_video_page(page):
    cors = {"Access-Control-Allow-Origin": "*"}
    page.route("https://site.example/**", lambda route: route.fulfill(body=VIDEO_PAGE, content_type="text/html"))
    page.route("https://cdn.example/**", lambda route: route.fulfill(body="#EXTM3U", headers=cors))


def test_the_bookmarklet_finds_the_videos_a_page_loaded(server, page):
    page.goto(server)
    code = page.get_attribute("#bookmarklet", "href").removeprefix("javascript:")
    serve_video_page(page)
    page.goto("https://site.example/watch/1")
    page.evaluate("window.loaded")
    page.evaluate("() => { window.open = (url) => { window.opened = url; }; }")
    page.evaluate(code)
    opened = page.evaluate("window.opened")
    params = page.evaluate("(u) => { const q = new URL(u).searchParams; return [q.get('url'), q.get('title'), q.getAll('media')]; }", opened)
    assert opened.startswith(f"{server}/?")
    assert params == [
        "https://site.example/watch/1",
        "Mi página de video",
        ["https://cdn.example/live/master.m3u8?token=abc", "https://cdn.example/clips/file.mp4"],  # manifests first
    ]


def picker_url(server):
    from urllib.parse import urlencode

    query = urlencode([("url", "https://site.example/watch/1"), ("title", "Mi página de video"),
                       ("media", "https://cdn.example/live/master.m3u8?token=abc"),
                       ("media", "https://cdn.example/clips/file.mp4")])
    return f"{server}/?{query}"


def test_videos_found_on_a_page_are_offered_and_sent_with_the_page_as_referer(server, page):
    page.goto(picker_url(server))
    page.wait_for_selector("#sources:not([hidden])")
    assert page.evaluate("document.activeElement.id") == "sources-title"
    assert page.locator("#source-list li").all_inner_texts() == [
        "Stream HLS · cdn.example · master.m3u8",
        "Archivo de video · cdn.example · file.mp4",
        "La página completa (que la analice sifón)",
    ]
    assert page.is_checked("#source-list input >> nth=0")
    page.click("#use-source")
    page.wait_for_selector("#card:not([hidden])")
    assert not page.is_visible("#sources")
    assert INFO_SEEN[-1] == {"url": "https://cdn.example/live/master.m3u8?token=abc",
                             "referer": "https://site.example/watch/1", "use_browser_cookies": False}
    assert page.inner_text("#title") == "Mi página de video"  # not the stream's own name

    download_and_wait(page)
    assert SESSIONS_SEEN[-1] == {"url": "https://cdn.example/live/master.m3u8?token=abc",
                                 "referer": "https://site.example/watch/1", "title": "Mi página de video",
                                 "use_browser_cookies": False}
    assert page.inner_text(f"{JOB} .job-title") == "Mi página de video"


def test_choosing_the_whole_page_sends_it_alone(server, page):
    page.goto(picker_url(server))
    page.check("#source-list input >> nth=2")
    page.click("#use-source")
    page.wait_for_selector("#card:not([hidden])")
    assert INFO_SEEN[-1] == {"url": "https://site.example/watch/1", "referer": None, "use_browser_cookies": False}
    download_and_wait(page)
    assert SESSIONS_SEEN[-1]["referer"] is None and SESSIONS_SEEN[-1]["title"] is None


def test_a_link_typed_by_hand_forgets_the_page_it_came_from(server, page):
    page.goto(picker_url(server))
    page.click("#use-source")
    page.wait_for_selector("#card:not([hidden])")
    page.click("#clear")
    search_another(page, "https://example.com/v")
    assert INFO_SEEN[-1]["referer"] is None
    assert page.inner_text("#title") == TITLE


# --- the browser session --------------------------------------------------------------------------


def zen_server(tmp_path):
    from app.browser_cookies import BrowserProfile

    return running_server(tmp_path, app_options={"profile_finder": lambda: BrowserProfile("Zen", tmp_path)})


def test_a_private_video_offers_to_try_with_the_browser_session(tmp_path, page):
    with zen_server(tmp_path) as server:
        search_url = "https://example.com/members"
        page.goto(server)
        page.fill("#url", search_url)
        page.click("#fetch")
        page.wait_for_selector("#with-session:not([hidden])")
        assert page.inner_text("#with-session") == "Probar con mi sesión de Zen"
        assert INFO_SEEN[-1]["use_browser_cookies"] is False

        page.click("#with-session")
        page.wait_for_selector("#card:not([hidden])")
        assert INFO_SEEN[-1]["use_browser_cookies"] is True and not page.is_visible("#with-session")
        page.click("#more summary")
        assert page.is_checked("#use-session") and "Zen" in page.inner_text("#session-opt")
        download_and_wait(page)
        assert SESSIONS_SEEN[-1]["use_browser_cookies"] is True
        assert "con tu sesión" in page.inner_text(f"{JOB} .job-sub")

        page.click("#clear")  # the site is remembered: the next search uses the session right away
        page.fill("#url", "https://example.com/members/2")
        assert page.inner_text("#site-note-text") == "En example.com se usa tu sesión de Zen."  # before searching
        search_another(page, "https://example.com/members/2")
        assert INFO_SEEN[-1]["use_browser_cookies"] is True
        assert "con tu sesión" in page.inner_text("#more summary")

        assert page.get_attribute("#more", "open") is not None  # "Más opciones" stays open between searches
        assert page.is_checked("#use-session")
        page.uncheck("#use-session")  # and forgotten when unticked
        download_and_wait(page)
        assert SESSIONS_SEEN[-1]["use_browser_cookies"] is False
        page.click("#clear")
        search_another(page)
        assert INFO_SEEN[-1]["use_browser_cookies"] is False


def test_without_a_browser_profile_the_session_is_never_offered(server, page):
    page.goto(server)
    page.fill("#url", "https://example.com/members")
    page.click("#fetch")
    page.wait_for_selector("#error:not([hidden])")
    assert not page.is_visible("#with-session")
    search_another(page)
    page.click("#more summary")
    assert not page.is_visible("#session-opt")


def test_a_remembered_site_can_be_forgotten(tmp_path, page):
    store = StateStore(tmp_path / "ui")
    store.put("prefs", {"sites": {"example.com": "audio", "other.example": "audio"}, "session_sites": ["example.com"]})
    from app.browser_cookies import BrowserProfile

    options = {"state": store, "profile_finder": lambda: BrowserProfile("Zen", tmp_path)}
    with running_server(tmp_path, app_options=options) as server:
        search(page, server)
        assert page.inner_text("#site-note-text") == "En example.com se usa solo audio y tu sesión de Zen."
        with saved(page, "prefs"):
            page.click("#forget-site")
        assert not page.is_visible("#site-note") and not page.is_checked("#use-session")
        assert store.get("prefs") == {"sites": {"other.example": "audio"}, "session_sites": []}
