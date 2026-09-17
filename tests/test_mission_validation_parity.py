from __future__ import annotations

from process import validate as mission_validate


def _arch_value(arch: object) -> str:
    return arch.value if hasattr(arch, "value") else str(arch)


def test_canonical_process_loader_owns_mission_model_validation() -> None:
    """P5 removed the duplicate core loader; validation now has one owner."""
    process_model = mission_validate.load_validated_mission("MISSION.yaml")
    assert sorted(_arch_value(mc.architecture) for mc in process_model.missions)
