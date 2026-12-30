"""Vendor details are configuration: a private file in production, the
fictional sample vendors otherwise."""

import json

import pytest
from test_invoices import SAMPLES

from excise import invoices as inv
from excise import vendors


@pytest.fixture
def custom(tmp_path, monkeypatch):
    cfg = {
        "vendors": [
            {
                "key": "x",
                "name": "Example One",
                "layout": "order-block",
                "portal": "https://x.test",
            },
            {
                "key": "y",
                "name": "Example Two",
                "layout": "banded",
                "markers": ["INITECH NATURALS"],
            },
            {
                "key": "z",
                "name": "Example Three",
                "layout": "banded",
                "markers": ["INITECH TOBACCO"],
            },
        ],
        "schedule_order": ["z", "y", "x"],
    }
    path = tmp_path / "vendors.json"
    path.write_text(json.dumps(cfg))
    monkeypatch.setenv("EXCISE_VENDORS", str(path))
    return path


def test_sample_vendors_are_the_default(monkeypatch):
    monkeypatch.delenv("EXCISE_VENDORS", raising=False)
    assert vendors.directory().names()[0] == "Acme Tobacco Co."


def test_names_and_markers_come_from_the_config(custom):
    acme = inv.extract(str(SAMPLES / "ACME_INV_0040100231.pdf"))
    naturals = inv.extract(str(SAMPLES / "Initech_3100005002.pdf"))
    assert acme.vendor == "Example One"  # the only order-block vendor: no marker needed
    assert naturals.vendor == "Example Two"
    assert vendors.directory().names() == ["Example Three", "Example Two", "Example One"]
    assert vendors.directory().portals() == {"x": ("Example One", "https://x.test")}


def test_shared_layout_without_a_marker_is_reported(tmp_path, monkeypatch):
    cfg = {
        "vendors": [
            {"key": "a", "name": "A", "layout": "banded", "markers": ["NOT ON THE PAGE"]},
            {"key": "b", "name": "B", "layout": "banded", "markers": ["NOR THIS"]},
        ]
    }
    path = tmp_path / "v.json"
    path.write_text(json.dumps(cfg))
    monkeypatch.setenv("EXCISE_VENDORS", str(path))
    r = inv.extract(str(SAMPLES / "Initech_3100005002.pdf"))
    assert r.vendor is None and not r.ok
    assert any("vendor not recognised" in n for n in r.notes)


def test_filename_number_is_cross_checked(tmp_path):
    wrong = tmp_path / "Initech_3100009999.pdf"
    wrong.write_bytes((SAMPLES / "Initech_3100005002.pdf").read_bytes())
    r = inv.extract(str(wrong))
    assert any("disagrees with filename" in n for n in r.notes)


def test_unknown_layout_is_rejected(tmp_path, monkeypatch):
    path = tmp_path / "v.json"
    path.write_text(json.dumps({"vendors": [{"key": "a", "name": "A", "layout": "nope"}]}))
    monkeypatch.setenv("EXCISE_VENDORS", str(path))
    with pytest.raises(ValueError, match="unknown layout"):
        vendors.directory()
