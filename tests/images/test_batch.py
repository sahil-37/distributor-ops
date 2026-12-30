"""Batch plumbing: request files, result parsing, screen answers."""
import json

import batch_retry as br

from imagesourcing import batch_gemini as bg


class TestJsonlWriter:
    def test_dedupes_keys_and_rolls_over(self, tmp_path):
        w = bg.JsonlWriter(tmp_path, "screen", max_bytes=200)
        w.add("a|0", {"x": "1" * 80})
        w.add("a|0", {"x": "dup"})
        w.add("a|1", {"x": "2" * 80})
        w.add("b|0", {"x": "3" * 80})
        lines = [json.loads(ln) for f in w.files for ln in f.read_text().splitlines()]
        assert [r["key"] for r in lines] == ["a|0", "a|1", "b|0"]
        assert len(w.files) >= 2

    def test_reopening_remembers_written_keys(self, tmp_path):
        bg.JsonlWriter(tmp_path, "final").add("p1", {"x": 1})
        w = bg.JsonlWriter(tmp_path, "final")
        w.add("p1", {"x": 2})
        w.add("p2", {"x": 3})
        keys = [json.loads(ln)["key"] for f in w.files for ln in f.read_text().splitlines()]
        assert keys == ["p1", "p2"]


class TestResults:
    def test_answers_errors_and_thoughts(self, monkeypatch):
        lines = [
            {"key": "p1", "response": {"candidates": [{"content": {"parts": [
                {"text": "thinking...", "thought": True}, {"text": '{"ok": 1}'}]}}]}},
            {"key": "p2", "error": {"code": 400, "message": "bad image"}},
            {"key": "p3", "response": {"candidates": []}},
        ]
        raw = "\n".join(json.dumps(x) for x in lines).encode()

        class Job:
            class state:
                name = "JOB_STATE_SUCCEEDED"
            class dest:
                file_name = "files/out"
            error = None

        class Files:
            def download(self, file):
                return raw

        class Client:
            files = Files()

        monkeypatch.setattr(bg, "_get_client", lambda: Client())
        monkeypatch.setattr(bg, "state", lambda name: Job())
        out = bg.results("batches/x")
        assert out["p1"]["text"] == '{"ok": 1}'
        assert "bad image" in out["p2"]["error"]
        assert "no answer" in out["p3"]["error"]


class TestParseScreen:
    def test_good_answer(self):
        text = '{"tiles": [{"letter": "a", "seen": "x", "verdict": "strong"}, {"letter": "E", "seen": "y", "verdict": "no"}]}'
        verdicts, err = br.parse_screen({"text": text}, 2)
        assert err is None and list(verdicts) == ["A"]  # E is not on a 2-photo grid

    def test_missing_error_and_garbage(self):
        assert br.parse_screen(None, 4)[1] == "no answer"
        assert "boom" in br.parse_screen({"error": "boom"}, 4)[1]
        assert "unparseable" in br.parse_screen({"text": "not json"}, 4)[1]


class TestDeadline:
    def test_value_error_and_overrun(self):
        import threading
        assert br.with_deadline(lambda: 5, 2, lambda why: why) == 5
        assert "boom" in br.with_deadline(lambda: (_ for _ in ()).throw(RuntimeError("boom")), 2, lambda w: w)
        stuck = threading.Event()
        assert "timed out" in br.with_deadline(lambda: stuck.wait(30), 0.2, lambda w: w)
        stuck.set()


class TestQuotaStop:
    def test_billing_errors_are_recognised(self):
        assert br.is_quota_error({"status": "error", "reason": "confirmation request failed: 402 RESOURCE_EXHAUSTED"})
        assert br.is_quota_error({"status": "error", "reason": "Your prepayment credits are depleted"})
        assert not br.is_quota_error({"status": "error", "reason": "finalists could not be downloaded again"})
        assert not br.is_quota_error({"status": "no_match", "reason": "RESOURCE_EXHAUSTED"})
