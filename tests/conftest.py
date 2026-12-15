"""Shared test setup."""
import pytest

from ymprint.fonts import catalog as font_catalog


@pytest.fixture(autouse=True)
def no_system_fonts(tmp_path_factory, monkeypatch):
    """
    Keeps tests off this computer's fonts and ymprint's cache folder: the system
    font catalog is an empty folder, and converted fonts go to a temporary one.
    Tests that need system fonts put them in `system_fonts_dir`.
    """
    system = tmp_path_factory.mktemp("system-fonts")
    monkeypatch.setattr(font_catalog, "_SYSTEM", font_catalog.FontCatalog([system]))
    monkeypatch.setenv("YMPRINT_FONT_CACHE", str(tmp_path_factory.mktemp("font-cache")))
    monkeypatch.delenv("YMPRINT_STRICT_FONTS", raising=False)
    return system
