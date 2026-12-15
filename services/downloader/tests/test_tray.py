"""Tray icon: closing the window leaves sifón running behind the icon that brings it back.

pystray and Pillow are how it is done on Windows; when either is missing the tray simply is not
there and closing the window quits sifón, as it did before.
"""
from types import SimpleNamespace

from app import tray


class FakeMenuItem:
    def __init__(self, text, action, default=False):
        self.text = text
        self.action = action
        self.default = default


class FakeMenu:
    def __init__(self, *items):
        self.items = items


class FakeIcon:
    def __init__(self, name, image, title, menu):
        self.name = name
        self.image = image
        self.title = title
        self.menu = menu
        self.ran = False
        self.stopped = False

    def run_detached(self, setup=None):
        self.ran = True

    def stop(self):
        self.stopped = True


def fake_pystray():
    return SimpleNamespace(Icon=FakeIcon, Menu=FakeMenu, MenuItem=FakeMenuItem)


def test_the_icon_offers_open_and_quit_and_quit_is_not_the_default():
    calls = []
    icon = tray.Tray(on_open=lambda: calls.append("open"), on_quit=lambda: calls.append("quit"))
    assert icon.start(pystray=fake_pystray(), image=object()) is True
    assert icon.icon.title == tray.TOOLTIP and icon.icon.name == "sifon"
    assert icon.icon.ran is True
    items = icon.icon.menu.items
    assert [i.text for i in items] == [tray.OPEN, tray.QUIT]
    assert items[0].default is True and items[1].default is False

    items[0].action()
    items[1].action()
    assert calls == ["open", "quit"]


def test_stopping_the_icon_stops_it_once():
    icon = tray.Tray(on_open=lambda: None, on_quit=lambda: None)
    icon.start(pystray=fake_pystray(), image=object())
    fake_icon = icon.icon
    icon.stop()
    assert fake_icon.stopped is True and icon.icon is None
    icon.stop()  # nothing left: no error


def test_without_pystray_there_is_no_tray(monkeypatch):
    monkeypatch.setattr(tray, "_load_pystray", lambda: None)
    icon = tray.Tray(on_open=lambda: None, on_quit=lambda: None)
    assert icon.start(image=object()) is False
    assert icon.started is False and icon.icon is None


def test_without_an_image_and_without_pillow_there_is_no_tray(monkeypatch):
    monkeypatch.setattr(tray, "icon_image", lambda path=None: None)
    icon = tray.Tray(on_open=lambda: None, on_quit=lambda: None)
    assert icon.start(pystray=fake_pystray()) is False


def test_without_an_ico_file_a_simple_square_is_drawn():
    image = tray.icon_image(None)
    assert image is not None and image.size == (64, 64)


def test_an_ico_file_is_used_when_there_is_one(tmp_path):
    from PIL import Image

    target = tmp_path / "sifon.ico"
    Image.new("RGBA", (32, 32), "red").save(target)
    image = tray.icon_image(str(target))
    assert image is not None and image.size == (32, 32)


def test_a_missing_or_broken_ico_file_falls_back_to_the_drawn_one(tmp_path):
    broken = tmp_path / "sifon.ico"
    broken.write_bytes(b"not an icon")
    image = tray.icon_image(str(broken))
    assert image is not None and image.size == (64, 64)


def test_a_tray_that_cannot_start_returns_false_and_forgets_the_icon(monkeypatch):
    class BrokenIcon(FakeIcon):
        def __init__(self, *args, **kwargs):
            raise OSError("sin bandeja")

    fake = SimpleNamespace(Icon=BrokenIcon, Menu=FakeMenu, MenuItem=FakeMenuItem)
    icon = tray.Tray(on_open=lambda: None, on_quit=lambda: None)
    assert icon.start(pystray=fake, image=object()) is False
    assert icon.icon is None and icon.started is False
