"""Flavour matching for background generation.

Two traps this guards against, both found in real catalogue rows:
  * the trailing parenthetical is a VENDOR code — "12PK LEMON LIME CAN (COKE)" is
    a lemon-lime soda from that bottler, and must not get a cola background;
  * a real flavour must beat a product-category fallback, so "SELTZER LEMON"
    resolves to lemon rather than generic seltzer bubbles.
"""
import pytest

# enhance.py needs the optional background-generation extra: pip install -e ".[enhance]"
pytest.importorskip("rembg")

from imagesourcing import enhance  # noqa: E402


@pytest.mark.parametrize("name,expected", [
    ("1L SELTZER LEMON", "lemon"),
    ("1L SELTZER BLACK CHERRY", "black cherry"),
    ("1L SELTZER CRAN-LIME", "cran-lime"),
    ("1L SELTZER RUBY RED GRAP", "ruby red"),
    ("2L ORANGE SODA (COKE)", "orange"),
    ("1L TONIC WATER (SPRINGCO)", "tonic"),
])
def test_flavour_resolution(name, expected):
    prompt = enhance._background_prompt(name)
    assert enhance.config.FLAVOR_BACKGROUND_HINTS[expected] in prompt


def test_vendor_code_is_not_a_flavour():
    """A lemon-lime soda from the cola bottler must not read as a cola."""
    prompt = enhance._background_prompt("12PK LEMON LIME CAN (COKE)")
    assert enhance.config.FLAVOR_BACKGROUND_HINTS["coke"] not in prompt


def test_specific_flavour_beats_category_fallback():
    lemon = enhance.config.FLAVOR_BACKGROUND_HINTS["lemon"]
    seltzer = enhance.config.FLAVOR_BACKGROUND_HINTS["seltzer"]
    prompt = enhance._background_prompt("1L SELTZER LEMON")
    assert lemon in prompt and seltzer not in prompt
