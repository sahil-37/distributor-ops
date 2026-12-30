"""Grid mode: background trim, close-ups, grid layout, screening fail-open
and shortlist order, and the close-up request layout."""
import pytest
from PIL import Image, ImageDraw

from imagesourcing.phase1 import process, screen, verify


def product_on(bg=(255, 255, 255), size=(1000, 1000), box=(400, 300, 600, 700)):
    img = Image.new("RGB", size, bg)
    ImageDraw.Draw(img).rectangle(box, fill=(200, 20, 20))
    return img


class TestTrim:
    def test_white_margin_is_cut_to_the_product(self):
        out = process.trim_background(product_on())
        # 200x400 product plus a small pad, instead of 1000x1000
        assert out.width < 260 and out.height < 460

    def test_any_uniform_border_colour_is_trimmed(self):
        out = process.trim_background(product_on(bg=(0, 0, 0)))
        assert out.width < 260

    def test_busy_edges_are_left_alone(self):
        img = product_on()
        ImageDraw.Draw(img).rectangle((0, 0, 40, 40), fill=(0, 90, 0))  # one odd corner
        assert process.trim_background(img).size == img.size

    def test_full_bleed_photo_is_left_alone(self):
        img = product_on(box=(5, 5, 994, 994))
        assert process.trim_background(img).size == img.size


class TestCloseups:
    def test_tall_photo_split_top_and_bottom_with_overlap(self):
        a, b = process.closeups(Image.new("RGB", (400, 1000)), 2)
        assert a.size == b.size == (400, 600)  # 60% each, so they overlap by 20%

    def test_wide_photo_split_left_and_right(self):
        a, b = process.closeups(Image.new("RGB", (1000, 400)), 2)
        assert a.size == (600, 400) and b.size == (600, 400)

    def test_zero_means_none(self):
        assert process.closeups(Image.new("RGB", (10, 10)), 0) == []


class TestGrid:
    def test_grid_is_square_and_fits_up_to_four(self):
        g = screen.make_grid([product_on()] * 3, tile=256)
        assert g.width == g.height == 2 * 256 + screen._GUTTER
        with pytest.raises(ValueError):
            screen.make_grid([product_on()] * 5)


class TestScreenAll:
    def run(self, monkeypatch, n, answers):
        calls = []

        def fake(name, grid, k, unit_size="", pack_count=1):
            g = len(calls)
            calls.append(k)
            if answers[g] == "fail":
                raise screen.ScreenError("down")
            return {letter: screen.TileVerdict(letter=letter, seen="x", verdict=v)
                    for letter, v in zip(screen.LETTERS, answers[g], strict=False) if v}

        monkeypatch.setattr(screen, "screen_grid", fake)
        # one at a time, so call order matches grid order
        monkeypatch.setattr(screen.config, "GRID_SCREEN_WORKERS", 1)
        images = [Image.new("RGB", (50, 50), "white") for _ in range(n)]
        return screen.screen_all("ROW", images), calls

    def test_one_call_per_grid_of_four(self, monkeypatch):
        recs, calls = self.run(monkeypatch, 6, [["no"] * 4, ["no"] * 2])
        assert calls == [4, 2] and [r["index"] for r in recs] == list(range(6))

    def test_failed_grid_fails_open(self, monkeypatch):
        recs, _ = self.run(monkeypatch, 8, [["no"] * 4, "fail"])
        assert [r["verdict"] for r in recs[4:]] == ["possible"] * 4
        assert all(r.get("screen_failed") for r in recs[4:])

    def test_every_grid_failing_is_an_error(self, monkeypatch):
        with pytest.raises(screen.ScreenError):
            self.run(monkeypatch, 5, ["fail", "fail"])

    def test_letter_left_out_is_kept_as_possible(self, monkeypatch):
        recs, _ = self.run(monkeypatch, 2, [["no", None]])
        assert recs[1]["verdict"] == "possible" and recs[1].get("missing_from_answer")


class TestShortlist:
    def test_strong_first_then_search_order_and_capped(self):
        recs = [{"index": i, "verdict": v} for i, v in
                enumerate(["possible", "no", "strong", "possible", "strong", "strong"])]
        assert screen.shortlist(recs, limit=4) == [2, 4, 5, 0]

    def test_nothing_kept_means_empty(self):
        assert screen.shortlist([{"index": 0, "verdict": "no"}]) == []


class TestCloseupRequest:
    def test_closeups_follow_their_photo_and_use_the_detailed_schema(self, monkeypatch):
        sent = {}

        class FakeModels:
            def generate_content(self, model, contents, config):
                sent.update(model=model, contents=contents, schema=config.response_schema)
                raise RuntimeError("stop here")  # not retryable; we only need the request

        class FakeClient:
            models = FakeModels()

        monkeypatch.setattr(verify, "_get_client", lambda: FakeClient())
        jpeg = process.encode_jpeg(Image.new("RGB", (20, 20), "white"))
        with pytest.raises(verify.VerifyError):
            verify.select_best("ROW", [jpeg, jpeg], closeups=[[jpeg, jpeg], [jpeg, jpeg]], model="m-strong")
        labels = [c for c in sent["contents"] if isinstance(c, str)][1:]
        assert labels == [
            "candidate_0 (full photo):",
            "candidate_0 close-up 1 of 2 (same photo, enlarged):",
            "candidate_0 close-up 2 of 2 (same photo, enlarged):",
            "candidate_1 (full photo):",
            "candidate_1 close-up 1 of 2 (same photo, enlarged):",
            "candidate_1 close-up 2 of 2 (same photo, enlarged):",
        ]
        assert sent["schema"] is verify.DetailedGeminiVerdict and sent["model"] == "m-strong"
        assert "close-up" in sent["contents"][0]

    def test_without_closeups_the_request_is_unchanged(self, monkeypatch):
        sent = {}

        class FakeModels:
            def generate_content(self, model, contents, config):
                sent.update(contents=contents, schema=config.response_schema)
                raise RuntimeError("stop")

        monkeypatch.setattr(verify, "_get_client", lambda: type("C", (), {"models": FakeModels()})())
        jpeg = process.encode_jpeg(Image.new("RGB", (20, 20), "white"))
        with pytest.raises(verify.VerifyError):
            verify.select_best("ROW", [jpeg])
        assert sent["schema"] is verify.GeminiVerdict and "candidate_0:" in sent["contents"]


class TestTransparency:
    def make_png(self, mode):
        img = Image.new("RGBA", (100, 100), (0, 0, 0, 0))  # invisible black
        ImageDraw.Draw(img).rectangle((40, 40, 60, 60), fill=(200, 20, 20, 255))
        if mode == "P":
            img = img.convert("P", palette=Image.Palette.ADAPTIVE)
            img.info["transparency"] = img.getpixel((0, 0))
        import io
        buf = io.BytesIO()
        img.save(buf, format="PNG", transparency=img.info.get("transparency")) if mode == "P" \
            else img.save(buf, format="PNG")
        return buf.getvalue()

    @pytest.mark.parametrize("mode", ["RGBA", "P"])
    def test_see_through_background_becomes_white_not_black(self, mode):
        out = process.open_rgb(process.to_jpeg_bytes(self.make_png(mode)))
        r, g, b = out.getpixel((5, 5))
        assert min(r, g, b) > 240  # white, not black
        r, g, b = out.getpixel((50, 50))
        assert r > 150 and g < 80  # the product itself is untouched

    def test_saved_catalogue_image_is_white_too(self, tmp_path):
        path = tmp_path / "x.jpg"
        process.resize_to_square(self.make_png("RGBA"), path)
        assert min(Image.open(path).convert("RGB").getpixel((5, 5))) > 240


class TestBlankGuard:
    def test_flat_and_tiny_images_are_blank(self):
        assert process.blank_reason(Image.new("RGB", (500, 500), "white"))
        assert process.blank_reason(Image.new("RGB", (500, 500), "black"))
        assert process.blank_reason(product_on(size=(40, 40), box=(10, 10, 30, 30)))

    def test_a_pale_product_on_white_is_not_blank(self):
        # a faint, clear-bag-like shape still counts as a photo
        img = Image.new("RGB", (800, 800), (255, 255, 255))
        ImageDraw.Draw(img).rectangle((150, 150, 650, 650), fill=(228, 230, 232), outline=(200, 200, 205), width=6)
        assert process.blank_reason(img) is None
        assert process.blank_reason(product_on()) is None


class TestDownloadLimits:
    class FakeResp:
        def __init__(self, chunks):
            self.raw = self
            self.chunks = iter(chunks)
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
        def raise_for_status(self):
            pass
        def read1(self, amt, decode_content):
            return next(self.chunks, b"")

    def run(self, monkeypatch, chunks, clock):
        from imagesourcing.phase1.search import Candidate
        ticks = iter(clock)
        monkeypatch.setattr(process.time, "monotonic", lambda: next(ticks))
        monkeypatch.setattr(process, "session", lambda: type("S", (), {
            "get": lambda self, url, timeout, stream: TestDownloadLimits.FakeResp(chunks)})())
        return process.download_image(Candidate("https://x/y.jpg", "", 0, 0, "", ""))

    def test_normal_download(self, monkeypatch):
        assert self.run(monkeypatch, [b"ab", b"cd"], [0, 1, 2]) == b"abcd"

    def test_trickling_server_is_cut_off(self, monkeypatch):
        with pytest.raises(process.ProcessError, match="too slow"):
            self.run(monkeypatch, [b"a"] * 10, [0] + [5 * i for i in range(1, 11)])

    def test_oversized_body_is_cut_off(self, monkeypatch):
        monkeypatch.setattr(process, "DOWNLOAD_MAX_BYTES", 3)
        with pytest.raises(process.ProcessError, match="too large"):
            self.run(monkeypatch, [b"ab", b"cd"], [0, 0, 0])


class TestProductFill:
    def test_small_product_on_canvas(self):
        assert process.product_fill(product_on(box=(450, 450, 550, 600))) < 0.2

    def test_grey_card_inside_white_canvas_is_trimmed_too(self):
        img = Image.new("RGB", (1000, 1000), "white")
        ImageDraw.Draw(img).rectangle((100, 100, 900, 900), fill=(232, 232, 232))
        ImageDraw.Draw(img).rectangle((460, 440, 540, 560), fill=(200, 20, 20))
        assert process.product_fill(img) < 0.2

    def test_large_product(self):
        assert process.product_fill(product_on(box=(100, 50, 900, 950))) > 0.85
