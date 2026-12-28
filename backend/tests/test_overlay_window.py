from __future__ import annotations

from pathlib import Path

import pytest

import overlay_app as oa

WORK = (0, 0, 1920, 1040)


def test_anchor_on_left_half_keeps_left_edge():
    # Mini HUD (340x38) dragged to the top-left: the drawer must grow out from the same left edge.
    anchor = oa._anchor_from_rect((40, 120, 380, 158), WORK)
    assert anchor == (40, 120, "left")
    assert oa._origin_from_anchor(anchor, (450, 660)) == (40, 120)


def test_anchor_on_right_half_keeps_right_edge():
    # Mini HUD at the top-right: the wider drawer opens leftwards so it stays under the mini, not off-screen.
    anchor = oa._anchor_from_rect((1560, 10, 1900, 48), WORK)
    assert anchor == (1900, 10, "right")
    assert oa._origin_from_anchor(anchor, (450, 660)) == (1450, 10)
    assert oa._origin_from_anchor(anchor, (340, 38)) == (1560, 10)


def test_resolve_position_uses_default_without_saved_point():
    assert oa._resolve_position(None, (450, 660), WORK, (1458, 12)) == (1458, 12)


def test_resolve_position_clamps_inside_monitor_work_area():
    assert oa._resolve_position((1800, 900), (450, 660), WORK, (1458, 12)) == (1470, 380)
    # Second monitor on the left (negative coordinates) is honoured.
    assert oa._resolve_position((-1500, 50), (450, 660), (-1920, 0, 0, 1040), (1458, 12)) == (-1500, 50)


def test_resolve_position_falls_back_when_monitor_is_gone():
    assert oa._resolve_position((-1500, 50), (450, 660), None, (1458, 12)) == (1458, 12)


def test_anchor_round_trip(tmp_path: Path):
    path = tmp_path / "overlay_positions.json"
    assert oa._load_anchor(path) is None
    oa._save_anchor(path, (40, 120, "left"))
    assert oa._load_anchor(path) == (40, 120, "left")
    # Old per-mode format or garbage is ignored instead of crashing.
    path.write_text('{"mini": [1, 2], "panel": [3, 4]}', encoding="utf-8")
    assert oa._load_anchor(path) is None
    path.write_text("not json", encoding="utf-8")
    assert oa._load_anchor(path) is None


def test_hotkey_only_active_in_game_or_overlay():
    own = 4242
    # The game, by program name (title-independent)
    assert oa._hotkey_allowed("Path of Exile 2", "PathOfExileSteam.exe", 10, own)
    assert oa._hotkey_allowed("Path of Exile 2", "PathOfExile_x64.exe", 10, own)
    # This overlay's own window
    assert oa._hotkey_allowed("Path of Assistant Overlay", "pythonw.exe", own, own)
    # A browser tab or video *about* PoE 2 is not the game
    assert not oa._hotkey_allowed("Path of Exile 2 Wiki - Google Chrome", "chrome.exe", 10, own)
    assert not oa._hotkey_allowed("Path of Exile 2 - YouTube", "msedge.exe", 11, own)
    assert not oa._hotkey_allowed("Discord", "Discord.exe", 12, own)
    # Program name unknown: only the game's exact title counts
    assert oa._hotkey_allowed("Path of Exile 2", "", 13, own)
    assert not oa._hotkey_allowed("Path of Exile 2 builds", "", 13, own)
    assert not oa._hotkey_allowed("", "", 0, own)


def test_same_item_copied_again_is_compared_again():
    # Same text inside the debounce window: ignore (PoE can write the clipboard twice).
    assert not oa._is_new_clip("item", 10.5, "item", 10.0)
    # Same item copied again later: compare again so the popup comes back.
    assert oa._is_new_clip("item", 13.0, "item", 10.0)
    assert oa._is_new_clip("other", 10.1, "item", 10.0)


def test_validate_hotkey_accepts_plain_and_modified_keys():
    assert oa._validate_hotkey(0x75, 0, "F6") == (0x75, 0, "F6")
    assert oa._validate_hotkey(0x44, oa.MOD_ALT | oa.MOD_SHIFT, "Alt+Shift+D") == (0x44, 5, "Alt+Shift+D")


def test_validate_hotkey_rejects_unusable_keys():
    for vk, mods in ((0x1B, 0), (0x11, 0), (0x01, 0), (0x43, oa.MOD_CONTROL), (0x75, 0x0008), (0, 0), (300, 0)):
        with pytest.raises(ValueError):
            oa._validate_hotkey(vk, mods, "x")


def test_hotkey_round_trip_and_defaults(tmp_path: Path):
    path = tmp_path / "overlay_settings.json"
    assert oa._load_hotkey(path) == oa.DEFAULT_HOTKEY  # missing file
    oa._save_hotkey(path, (0x75, 0, "F6"))
    assert oa._load_hotkey(path) == (0x75, 0, "F6")
    path.write_text('{"hotkey": {"vk": 27, "mods": 0}}', encoding="utf-8")  # Esc is not allowed
    assert oa._load_hotkey(path) == oa.DEFAULT_HOTKEY
    path.write_text("garbage", encoding="utf-8")
    assert oa._load_hotkey(path) == oa.DEFAULT_HOTKEY


OVERLAY, GAME = 11, 22


class _User32:
    """Just the window calls that can move the focus."""

    def __init__(self, foreground: int, game: int = GAME) -> None:
        self.foreground, self.game, self.shown = foreground, game, []

    def FindWindowW(self, _cls, title):
        return {oa.OVERLAY_TITLE: OVERLAY, oa.GAME_WINDOW_TITLE: self.game}.get(title, 0)

    def IsWindow(self, _hwnd):
        return True

    def GetForegroundWindow(self):
        return self.foreground

    def SetForegroundWindow(self, hwnd):
        self.foreground = hwnd

    def ShowWindow(self, hwnd, how):
        self.shown.append((hwnd, how))

    def SetWindowPos(self, hwnd, _after, _x, _y, _w, _h, flags):
        if not flags & oa.SWP_NOACTIVATE:
            self.foreground = hwnd
        return True


class _Window:
    def show(self):
        raise AssertionError("pywebview's show() activates the window")


@pytest.fixture
def overlay(monkeypatch):
    def make(foreground: int, game: int = GAME):
        user32 = _User32(foreground, game)
        monkeypatch.setattr(oa, "IS_WINDOWS", True)
        monkeypatch.setattr(oa, "_user32", user32, raising=False)
        monkeypatch.setattr(oa, "_get_clipboard_seq", lambda: 0)
        monkeypatch.setattr(oa, "_load_anchor", lambda _path: None)
        monkeypatch.setattr(oa.OverlayController, "_remember_user_position", lambda _self: None)
        monkeypatch.setattr(oa.OverlayController, "_apply_win32_styles", lambda _self, **_kw: None)
        monkeypatch.setattr(oa.OverlayController, "_anchor_geometry", lambda _self, _mode, **_kw: (0, 0, 450, 660))
        controller = oa.OverlayController(port=0)
        controller.attach_window(_Window())
        return controller, user32

    return make


def test_opening_and_closing_the_drawer_leaves_the_game_in_front(overlay):
    controller, user32 = overlay(foreground=GAME)
    for mode in ("drawer", "mini", "compare", "mini"):
        oa.OverlayBridge(controller).set_mode(mode)
        assert user32.foreground == GAME


def test_a_hidden_overlay_comes_back_without_taking_the_focus(overlay):
    controller, user32 = overlay(foreground=GAME)
    controller._hidden_by_focus = True
    controller.set_mode("drawer")
    assert user32.shown == [(OVERLAY, oa.SW_SHOWNOACTIVATE)] and user32.foreground == GAME


def test_closing_a_clicked_overlay_gives_the_focus_back_to_the_game(overlay):
    controller, user32 = overlay(foreground=OVERLAY)
    controller.set_mode("drawer")
    assert user32.foreground == OVERLAY  # still in use: the player may be typing
    controller.set_mode("mini")
    assert user32.foreground == GAME


@pytest.mark.parametrize(("foreground", "game"), [(33, GAME), (OVERLAY, 0)])
def test_closing_the_overlay_moves_no_other_focus(overlay, foreground, game):
    controller, user32 = overlay(foreground, game)
    controller.set_mode("mini")
    assert user32.foreground == foreground
