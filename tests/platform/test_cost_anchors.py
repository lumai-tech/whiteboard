"""The cost-anchor catalogue and its strict loader (Arc B2).

`data/catalogue/programme/cost_anchors.yaml` holds the launch-cost band and the
hosted all-up anchor that the Programme board renders. Before Arc B2 these were
module constants in the projection layer: uncited economic assumptions presented
as evidence, which `system.md` principle 6 says should not exist.

Relocating a number does not make it sourced, so the entries are marked
`is_placeholder: true`. These tests pin two things that matter more than the
values:

  1. **The values did not change.** The relocation was behaviour-preserving; the
     board renders what it rendered before.
  2. **Loading fails closed.** A missing file, missing key, non-numeric value or
     absent `source` raises. That is the whole point of the exercise — a silent
     fallback is how an uncited default became indistinguishable from a sourced
     figure, and reintroducing one would undo Arc B2 while leaving the catalogue
     file in place to look reassuring.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml

from process.platform.api import _cost_anchors
from process.platform.api._cost_anchors import (
    CostAnchorCatalogueError,
    load_cost_anchors,
)

_CATALOGUE = Path("data/catalogue/programme/cost_anchors.yaml")


def test_values_match_the_constants_they_replaced() -> None:
    """Arc B2 moved these figures; it did not change them."""
    anchors = load_cost_anchors()
    assert anchors.launch_cost_per_kg_low_gbp == 8_000.0
    assert anchors.launch_cost_per_kg_high_gbp == 15_000.0
    assert anchors.hosted_all_up_anchor_gbp == 1_200_000.0
    assert anchors.hosted_all_up_anchor_half_range_gbp == 300_000.0


def test_every_anchor_declares_its_provenance() -> None:
    """A figure with no `source` at all is rejected, sourced or not.

    An unsourced value is recorded as `{placeholder} ...` plus
    `is_placeholder: true` — never as a bare number, which is the state Arc B2
    removed.
    """
    anchors = load_cost_anchors()
    for provenance in (anchors.launch_cost_provenance, anchors.hosted_anchor_provenance):
        assert provenance.source.strip(), "anchor carries no source"


def test_current_anchors_are_honestly_flagged_as_placeholders() -> None:
    """These are first-pass scoping figures and must not read as sourced.

    When a real citation replaces one, flip `is_placeholder` in the catalogue and
    update this test in the same change — that edit is the point at which someone
    states, deliberately, that a number is now defensible to a review board.
    """
    anchors = load_cost_anchors()
    assert anchors.launch_cost_provenance.is_placeholder
    assert not anchors.launch_cost_provenance.is_sourced
    assert anchors.hosted_anchor_provenance.is_placeholder
    assert not anchors.hosted_anchor_provenance.is_sourced
    assert anchors.launch_cost_provenance.source.startswith("{placeholder}")
    assert anchors.hosted_anchor_provenance.source.startswith("{placeholder}")


def test_missing_catalogue_raises_rather_than_defaulting(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """No hardcoded fallback. An absent anchor is an error to fix, not a zero."""
    monkeypatch.setattr(_cost_anchors, "_CATALOGUE", tmp_path / "absent.yaml")
    with pytest.raises(CostAnchorCatalogueError, match="missing cost-anchor catalogue"):
        load_cost_anchors()


@pytest.mark.parametrize(
    ("mutate", "expected"),
    [
        pytest.param(
            lambda payload: payload.pop("launch_cost_per_kg"),
            "missing the 'launch_cost_per_kg' mapping",
            id="section-absent",
        ),
        pytest.param(
            lambda payload: payload["hosted_all_up_anchor"].pop("value_gbp"),
            "value_gbp must be a number",
            id="value-absent",
        ),
        pytest.param(
            lambda payload: payload["launch_cost_per_kg"].update({"low_gbp": "8000"}),
            "low_gbp must be a number",
            id="value-is-a-string",
        ),
        pytest.param(
            lambda payload: payload["launch_cost_per_kg"].pop("source"),
            "must carry a non-empty 'source'",
            id="source-absent",
        ),
        pytest.param(
            lambda payload: payload["launch_cost_per_kg"].pop("is_placeholder"),
            "must carry a boolean 'is_placeholder'",
            id="placeholder-flag-absent",
        ),
        pytest.param(
            lambda payload: payload["launch_cost_per_kg"].update(
                {"is_placeholder": "false"}
            ),
            "must carry a boolean 'is_placeholder'",
            id="placeholder-flag-is-a-string",
        ),
        pytest.param(
            lambda payload: payload["launch_cost_per_kg"].update(
                {"low_gbp": 20_000.0, "high_gbp": 15_000.0}
            ),
            "band edges are inverted",
            id="band-inverted",
        ),
    ],
)
def test_malformed_catalogue_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    mutate,  # noqa: ANN001 - parametrised callable
    expected: str,
) -> None:
    payload = yaml.safe_load(_CATALOGUE.read_text())
    mutate(payload)
    broken = tmp_path / "cost_anchors.yaml"
    broken.write_text(yaml.safe_dump(payload))
    monkeypatch.setattr(_cost_anchors, "_CATALOGUE", broken)
    with pytest.raises(CostAnchorCatalogueError, match=expected):
        load_cost_anchors()
