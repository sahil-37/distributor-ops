"""The "Find an image" job: progress, result and files, with the pipeline stubbed."""

import importlib.util
import json
from pathlib import Path

import pytest
from PIL import Image

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "images" / "find_image.py"


@pytest.fixture
def job(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("find_image", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    monkeypatch.setattr(mod, "RUNS_DIR", tmp_path)
    return mod


def status(tmp_path):
    return json.loads((tmp_path / "r" / "status.json").read_text())


@pytest.mark.parametrize(("height", "small"), [(800, False), (90, True)])
def test_found_image_is_watermarked_and_reported(job, tmp_path, monkeypatch, height, small):
    def fake(item_id, name, library_dir, traces_dir, on_stage, **_):
        on_stage("download", {"downloaded_count": 30})
        on_stage("screen", {"kept": 5})
        assert status(tmp_path)["step"] == "judge"
        photo = Image.new("RGB", (1000, 1000), "white")
        photo.paste("navy", (450, 100, 550, 100 + height))
        photo.save(library_dir / f"{item_id}.jpg")
        obs = [{"index": 2, "detected_flavour": "Cola", "detected_unit_size": "12 OZ",
                "detected_pack_count": 1}]
        (traces_dir / f"{item_id}.json").write_text(json.dumps(
            {"confirm": {"chosen": 2}, "gemini_verify": {"parsed_verdict": {"observations": obs}}}))
        return {"id": item_id, "name": name, "status": "accepted", "confidence": 0.97, "source": "x"}

    monkeypatch.setattr(job, "process_product_grid", fake)
    job.run("r", "COLA 12OZ", "", "12 OZ")
    s = status(tmp_path)
    assert (s["status"], s["found"], s["matched"], s["check"]) == ("done", 30, 5, small)
    assert [f["label"] for f in s["flags"]] == (["Small photo"] if small else [])
    assert "source" not in s  # kept in photo.json, not shown
    assert s["seen"] == {"variant": "Cola", "size": "12 OZ", "pack": 1}
    assert (tmp_path / "r" / "image.jpg").read_bytes() != (tmp_path / "r" / "photo.jpg").read_bytes()


def test_no_match_gives_no_image(job, tmp_path, monkeypatch):
    monkeypatch.setattr(job, "process_product_grid",
                        lambda *a, **k: {"status": "no_match", "reason": "nothing fits"})
    job.run("r", "COLA", "", "")
    assert status(tmp_path)["status"] == "none" and not (tmp_path / "r" / "image.jpg").exists()


def test_a_crash_is_reported_not_left_running(job, tmp_path, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(job, "process_product_grid", boom)
    with pytest.raises(RuntimeError):
        job.run("r", "COLA", "", "")
    assert status(tmp_path)["status"] == "error"
