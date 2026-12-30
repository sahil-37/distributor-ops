"""The single-photo confirmation: the model reports, code decides."""

import pytest

from imagesourcing import config
from imagesourcing.phase1.verify import ConfirmAnswer, decide_confirmation


def answer(**changes):
    base = dict(
        row_brand="Basic Home", photo_brand="Basic Home", brand="same", row_item="plastic spoons",
        photo_item="plastic spoons", item="same", variant="same", shows_front=True,
        one_product=True, confidence=0.97,
    )
    return ConfirmAnswer(**{**base, **changes})


def test_a_match_keeps_its_confidence():
    c = decide_confirmation(answer())
    assert c.same_product and c.confidence == 0.97 and c.doubts == []


@pytest.mark.parametrize("field", ["brand", "item", "variant"])
def test_any_contradiction_rejects_however_confident(field):
    c = decide_confirmation(answer(**{field: "different"}, confidence=1.0))
    assert not c.same_product and field in c.seen


@pytest.mark.parametrize("change", [{"brand": "unclear"}, {"item": "unclear"}, {"one_product": False}])
def test_missing_evidence_goes_to_a_person(change):
    c = decide_confirmation(answer(**change, confidence=1.0))
    assert c.same_product
    assert config.REVIEW_LOW <= c.confidence < config.AUTO_ACCEPT


def test_an_unreadable_variant_alone_is_not_a_doubt():
    assert decide_confirmation(answer(variant="unclear")).doubts == []
