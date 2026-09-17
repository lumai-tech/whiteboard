"""T2 stable launch/recovery selection and immutable-context contracts."""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from process.platform.entry_descent_context import (
    EntryDescentContextCache,
    EntryDescentSelectionError,
    entry_descent_run_key,
    entry_descent_selection_options,
    resolve_entry_descent_context,
)
from schema.entry_descent import EntryDescentRunSelection

_ROOT = Path(__file__).resolve().parents[2]
_SCENARIO_KEY = "hosted_reentry"
_BODY_ID = "reentry_cubesat"


def _selection(
    *, launch_product_id: str, recovery_package_id: str, body_id: str = _BODY_ID
) -> EntryDescentRunSelection:
    return EntryDescentRunSelection(
        scenario_key=_SCENARIO_KEY,
        body_id=body_id,
        launch_product_id=launch_product_id,
        recovery_package_id=recovery_package_id,
    )


def test_complete_reviewed_selection_matrix_resolves_to_unique_immutable_runs() -> None:
    options = entry_descent_selection_options(_ROOT)

    assert [item.product_id for item in options.launch_products] == [
        "ariane6_leo",
        "falcon9_bandwagon",
        "falcon9_transporter",
        "rocketlab_electron",
    ]
    assert [item.package_id for item in options.recovery_packages] == [
        "synthetic:azores_region_demo_v0",
        "synthetic:koonibba_region_demo_v0",
    ]
    assert options.default_selection == _selection(
        launch_product_id="falcon9_transporter",
        recovery_package_id="synthetic:koonibba_region_demo_v0",
    )

    resolved = [
        resolve_entry_descent_context(
            _selection(launch_product_id=launch.product_id, recovery_package_id=recovery.package_id), root=_ROOT
        )
        for launch in options.launch_products
        for recovery in options.recovery_packages
    ]

    assert len(resolved) == 8
    assert len({item.context.identity.run_id for item in resolved}) == 8
    for item in resolved:
        identity = item.context.identity
        assert identity.launch_product_id == item.launch_product.product_id
        assert identity.recovery_package_id == item.recovery_package.package_id
        assert entry_descent_run_key(item.context) == identity.run_id
        assert [digest.name for digest in identity.dependency_digests] == sorted(
            digest.name for digest in identity.dependency_digests
        )
        assert {
            "deployment_mass",
            "environment",
            "launch_catalogue",
                "mission_tolerance",
                "model_version_set",
                "propulsion_requirement_profile",
                "recovery_package_catalogue",
            "recovery_scenario",
                "tps_inputs",
                "tps_kinetics_catalogue",
                "tps_material_catalogue",
                "tps_response_profile",
        } == {digest.name for digest in identity.dependency_digests}


def test_unknown_or_incompatible_selection_fails_closed_without_a_default() -> None:
    with pytest.raises(ValidationError, match="launch_product_id"):
        _selection(launch_product_id="Falcon 9 Transporter", recovery_package_id="synthetic:koonibba_region_demo_v0")
    with pytest.raises(EntryDescentSelectionError, match="unknown launch product ID"):
        resolve_entry_descent_context(
            _selection(launch_product_id="unknown_launch", recovery_package_id="synthetic:koonibba_region_demo_v0"),
            root=_ROOT,
        )
    with pytest.raises(ValidationError, match="recovery_package_id"):
        _selection(launch_product_id="falcon9_transporter", recovery_package_id="Koonibba")
    with pytest.raises(EntryDescentSelectionError, match="unknown recovery package ID"):
        resolve_entry_descent_context(
            _selection(launch_product_id="falcon9_transporter", recovery_package_id="unknown_recovery"), root=_ROOT
        )
    with pytest.raises(EntryDescentSelectionError, match="incompatible with the selected body"):
        resolve_entry_descent_context(
            _selection(
                launch_product_id="falcon9_transporter",
                recovery_package_id="synthetic:koonibba_region_demo_v0",
                body_id="service_module",
            ),
            root=_ROOT,
        )


def test_invalid_catalogued_workspace_default_fails_closed(tmp_path: Path) -> None:
    _copy_data(tmp_path)
    package_path = tmp_path / "data/catalogue/recovery/entry_descent_packages.yaml"
    packages = yaml.safe_load(package_path.read_text())
    packages["default_selection"]["recovery_package_id"] = "unknown_recovery"
    package_path.write_text(yaml.safe_dump(packages, sort_keys=False))

    with pytest.raises(EntryDescentSelectionError, match="unknown recovery package ID"):
        entry_descent_selection_options(tmp_path)


def test_invalid_q1_perigee_commitment_contract_fails_closed(tmp_path: Path) -> None:
    _copy_data(tmp_path)
    package_path = tmp_path / "data/catalogue/recovery/entry_descent_packages.yaml"
    packages = yaml.safe_load(package_path.read_text())
    packages["q1_access_atlas_screening"]["target_perigee_altitude_m"] = 90_000.0
    package_path.write_text(yaml.safe_dump(packages, sort_keys=False))

    with pytest.raises(EntryDescentSelectionError, match="atmospheric-commitment threshold"):
        entry_descent_selection_options(tmp_path)


def test_selection_or_source_change_invalidates_the_complete_run_key(tmp_path: Path) -> None:
    baseline = resolve_entry_descent_context(
        _selection(launch_product_id="falcon9_transporter", recovery_package_id="synthetic:koonibba_region_demo_v0"),
        root=_ROOT,
    )
    other_launch = resolve_entry_descent_context(
        _selection(launch_product_id="rocketlab_electron", recovery_package_id="synthetic:koonibba_region_demo_v0"),
        root=_ROOT,
    )
    other_recovery = resolve_entry_descent_context(
        _selection(launch_product_id="falcon9_transporter", recovery_package_id="synthetic:azores_region_demo_v0"),
        root=_ROOT,
    )
    assert len({entry_descent_run_key(item.context) for item in (baseline, other_launch, other_recovery)}) == 3

    _copy_data(tmp_path)
    scenario_path = tmp_path / "data/scenarios/hosted_reentry.controlled_recovery_koonibba_targeting_synthetic.yaml"
    scenario = yaml.safe_load(scenario_path.read_text())
    for phase in scenario["phases"]:
        if phase.get("kind") == "deorbit_burn":
            phase["state"]["geographic_entry"]["vehicle"]["drag_coefficient"] = 1.6
    scenario_path.write_text(yaml.safe_dump(scenario, sort_keys=False))
    changed_source = resolve_entry_descent_context(
        _selection(launch_product_id="falcon9_transporter", recovery_package_id="synthetic:koonibba_region_demo_v0"),
        root=tmp_path,
    )
    assert entry_descent_run_key(changed_source.context) != entry_descent_run_key(baseline.context)
    assert changed_source.context.tps_input_digest != baseline.context.tps_input_digest


def test_cache_restores_only_the_complete_validated_t2_context() -> None:
    cache = EntryDescentContextCache(_ROOT)
    selection = _selection(
        launch_product_id="falcon9_transporter", recovery_package_id="synthetic:koonibba_region_demo_v0"
    )

    first = cache.resolve(selection)
    restored = cache.resolve(selection)

    assert restored is first
    assert cache.restore(first.context) is first
    changed_selection = _selection(
        launch_product_id="rocketlab_electron", recovery_package_id="synthetic:koonibba_region_demo_v0"
    )
    changed = cache.resolve(changed_selection)
    assert cache.restore(changed.context) is changed
    assert cache.restore(first.context) is first


def test_duplicate_reviewed_product_id_is_an_explicit_ambiguity(tmp_path: Path) -> None:
    _copy_data(tmp_path)
    catalogue_path = tmp_path / "data/catalogue/launch/falcon9_transporter.yaml"
    catalogue = yaml.safe_load(catalogue_path.read_text())
    duplicate = dict(catalogue["products"][0])
    duplicate["model"] = "Deliberately duplicate test product"
    catalogue["products"].append(duplicate)
    catalogue_path.write_text(yaml.safe_dump(catalogue, sort_keys=False))

    with pytest.raises(EntryDescentSelectionError, match="ambiguous launch product IDs: falcon9_transporter"):
        entry_descent_selection_options(tmp_path)


def _copy_data(destination: Path) -> None:
    shutil.copytree(_ROOT / "data", destination / "data")
