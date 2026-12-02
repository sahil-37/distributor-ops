"""Second-attempt sourcing: candidate merging, query cleanup, the upgrade-only
comparison, and the enhancer's fail-safe."""
import pytest
import resource_issues as ri

from imagesourcing.phase1 import query_enhance, search
from imagesourcing.phase1.search import Candidate


def cand(url):
    return Candidate(url=url, source="x.com", width=1, height=1, title="", snippet="")


class TestMergeCandidates:
    def test_round_robin_keeps_every_query_represented(self):
        a = [cand(f"https://a/{i}.jpg") for i in range(5)]
        b = [cand(f"https://b/{i}.jpg") for i in range(5)]
        merged = search.merge_candidates([a, b], limit=4)
        assert [c.url for c in merged] == [
            "https://a/0.jpg", "https://b/0.jpg", "https://a/1.jpg", "https://b/1.jpg"]

    def test_duplicates_dropped_ignoring_query_string_and_case(self):
        a = [cand("https://cdn/x.jpg?w=200")]
        b = [cand("https://CDN/x.jpg?w=800"), cand("https://cdn/y.jpg")]
        merged = search.merge_candidates([a, b], limit=10)
        assert [c.url for c in merged] == ["https://cdn/x.jpg?w=200", "https://cdn/y.jpg"]

    def test_one_failed_query_does_not_sink_the_rest(self, monkeypatch):
        def fake(q, mock=False, count=None):
            if q == "bad":
                raise search.SearchError("boom")
            return [cand(f"https://{q}/1.jpg")]
        monkeypatch.setattr(search, "get_candidates", fake)
        errors = []
        merged, hits = search.get_candidates_multi(["good", "bad"], errors_out=errors)
        assert [c.url for c in merged] == ["https://good/1.jpg"]
        assert hits == [1, 0] and len(errors) == 1

    def test_every_query_failing_is_still_an_error(self, monkeypatch):
        def fail(q, mock=False, count=None):
            raise search.SearchError("down")
        monkeypatch.setattr(search, "get_candidates", fail)
        with pytest.raises(search.SearchError):
            search.get_candidates_multi(["a", "b"])


class TestQueryCleanup:
    def test_drops_base_query_duplicates_and_blanks_and_caps(self):
        out = query_enhance._clean(
            ["AJAX dish 12.6 oz", "  ", "ajax  DISH 12.6 OZ", "Ajax grapefruit dish soap", "third", "fourth"],
            base_query="AJAX DISH 12.6 OZ", limit=2)
        assert out == ["Ajax grapefruit dish soap", "third"]

    def test_previous_attempt_summary_carries_flags_and_reason(self):
        text = query_enhance.describe_previous({
            "status": "accepted", "reason": "tier 2: clean shot",
            "flags": [{"code": "unit_shown_for_pack", "label": "Single unit shown for a multipack row"}],
        })
        assert "Single unit shown for a multipack row" in text and "tier 2" in text

    def test_enhancer_failure_falls_back_to_no_extra_queries(self, monkeypatch):
        from imagesourcing.phase1 import verify

        def broken():
            raise RuntimeError("quota exhausted")
        monkeypatch.setattr(verify, "_get_client", broken)
        trace = {}
        assert query_enhance.enhance_queries("AJAX DISH", "AJAX DISH", trace_out=trace) == []
        assert "quota exhausted" in trace["error"]


class TestUpgradeOnly:
    def test_any_pick_beats_no_image(self):
        assert ri.is_better("review", {"low_confidence"}, "no_match", set())

    def test_accepted_beats_review(self):
        assert ri.is_better("accepted", {"unit_shown_for_pack"}, "review", set())

    def test_less_serious_worst_flag_wins_within_accepted(self):
        assert ri.is_better("accepted", {"size_unverified"}, "accepted", {"unit_shown_for_pack"})

    def test_tie_keeps_the_current_result(self):
        # Same status, same worst-flag level: a re-roll is churn, not progress.
        assert not ri.is_better("accepted", {"pack_shown_for_single"}, "accepted", {"unit_shown_for_pack"})

    def test_never_downgrades(self):
        assert not ri.is_better("no_match", set(), "accepted", {"unit_shown_for_pack"})
        assert not ri.is_better("review", set(), "accepted", {"unit_shown_for_pack"})

    def test_buckets(self):
        assert ri.bucket_of("accepted", {"unit_shown_for_pack", "low_confidence"}) == "tier4"
        assert ri.bucket_of("accepted", {"not_studio_shot"}) == "tier3"
        assert ri.bucket_of("accepted", {"size_unverified"}) is None  # tiers 1-2 are fine as they are
        assert ri.bucket_of("no_match", set()) == "no_match"


class TestOutcome:
    def test_no_image_before_is_promoted(self):
        assert ri.outcome_for("accepted", set(), "no_match", set()) == "promoted"

    def test_existing_image_is_only_proposed(self):
        # The trial case: fewer flags on a barcode-label photo must not
        # silently replace a correct pack shot.
        assert ri.outcome_for("accepted", {"size_not_in_catalogue"},
                              "accepted", {"low_confidence"}) == "proposed"
        assert ri.outcome_for("accepted", set(), "review", {"low_confidence"}) == "proposed"

    def test_not_better_or_error_is_kept(self):
        assert ri.outcome_for("no_match", set(), "review", {"low_confidence"}) == "kept"
        assert ri.outcome_for("error", set(), "no_match", set()) == "kept"


class TestSinglePhotoConfirmation:
    """pipeline._confirm_choice with the model call stubbed out."""

    @staticmethod
    def obs(i, tier=2, eligible=True, **over):
        o = dict(index=i, eligible=eligible, tier=tier, flavour_ok=True, container_ok=True,
                 size_ok=True, packcount_ok=True, clean_ok=True, has_overlay=False,
                 shows_pack=False, detected_pack_count=1, detected_unit_size="",
                 is_studio_shot=True, label_legible=True, reason=f"c{i}")
        o.update(over)
        return o

    def run(self, monkeypatch, tmp_path, verdict, answers):
        from imagesourcing import pipeline
        from imagesourcing.phase1 import verify
        from imagesourcing.tracelog import Trace

        seen = []

        def fake(name, jpeg, unit_size="", pack_count=1):
            idx = int(jpeg.decode())
            seen.append(idx)
            front, same, conf = answers[idx]
            return verify.Confirmation(shows_front=front, same_product=same, seen="x", confidence=conf)

        monkeypatch.setattr(verify, "confirm_choice", fake)
        images = [str(i).encode() for i in range(len(verdict.observations))]
        pipeline._confirm_choice(verdict, images, "CHEX MIX BOLD", "", 1, Trace("1", "x", traces_dir=tmp_path))
        return seen

    def make(self, observations, best=0, confidence=0.95):
        from imagesourcing.phase1.verify import Verdict
        return Verdict(best_index=best, confidence=confidence, reason="tier 2: c0",
                       required={}, observations=observations)

    def test_confirmed_pick_keeps_lower_of_both_confidences(self, monkeypatch, tmp_path):
        v = self.make([self.obs(0)])
        self.run(monkeypatch, tmp_path, v, {0: (True, True, 0.85)})
        assert v.best_index == 0 and v.confidence == 0.85

    def test_back_of_pack_pick_falls_back_to_next_eligible(self, monkeypatch, tmp_path):
        v = self.make([self.obs(0), self.obs(1, eligible=False), self.obs(2, tier=3), self.obs(3, tier=1)])
        seen = self.run(monkeypatch, tmp_path, v,
                        {0: (False, True, 0.9), 3: (True, True, 0.9), 2: (True, True, 0.9)})
        # Ineligible candidate 1 is never tried; tier 1 is tried before tier 3.
        assert seen == [0, 3] and v.best_index == 3
        assert "failed single-photo confirmation" in v.reason

    def test_fallback_must_pass_the_deterministic_gate(self, monkeypatch, tmp_path):
        v = self.make([self.obs(0), self.obs(1, shows_pack=True, detected_pack_count=12)])
        seen = self.run(monkeypatch, tmp_path, v, {0: (False, True, 0.9), 1: (True, True, 0.9)})
        assert seen == [0] and v.best_index is None

    def test_nothing_confirms_means_no_image(self, monkeypatch, tmp_path):
        v = self.make([self.obs(0), self.obs(1)])
        self.run(monkeypatch, tmp_path, v, {0: (True, False, 0.9), 1: (False, False, 0.2)})
        assert v.best_index is None and v.confidence == 0.0
        assert v.reason.startswith("no pick survived single-photo confirmation")
