from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping


@dataclass(frozen=True)
class L2MaterialFieldRequirement:
    path: str
    description: str


L2_REQUIRED_FIELD_REQUIREMENTS: tuple[L2MaterialFieldRequirement, ...] = (
    L2MaterialFieldRequirement(
        path="material_kinetics.virgin_density_kg_m3",
        description="Virgin material density for decomposing-solid state evolution.",
    ),
    L2MaterialFieldRequirement(
        path="material_kinetics.char_density_kg_m3",
        description="Char density for decomposing-solid property blending.",
    ),
    L2MaterialFieldRequirement(
        path="material_kinetics.component_mass_fractions.resin",
        description="Resin mass fraction for multi-component decomposition.",
    ),
    L2MaterialFieldRequirement(
        path="material_kinetics.component_mass_fractions.fiber",
        description="Fiber mass fraction for multi-component decomposition.",
    ),
    L2MaterialFieldRequirement(
        path="material_kinetics.arrhenius.resin.pre_exponential_1_s",
        description="Resin Arrhenius pre-exponential factor.",
    ),
    L2MaterialFieldRequirement(
        path="material_kinetics.arrhenius.resin.activation_energy_j_mol",
        description="Resin Arrhenius activation energy.",
    ),
    L2MaterialFieldRequirement(
        path="material_kinetics.arrhenius.fiber.pre_exponential_1_s",
        description="Fiber Arrhenius pre-exponential factor.",
    ),
    L2MaterialFieldRequirement(
        path="material_kinetics.arrhenius.fiber.activation_energy_j_mol",
        description="Fiber Arrhenius activation energy.",
    ),
    L2MaterialFieldRequirement(
        path="material_kinetics.state_property_curves.temperature_k",
        description="Temperature grid for state-dependent thermal properties.",
    ),
    L2MaterialFieldRequirement(
        path="material_kinetics.state_property_curves.k_virgin_w_mk",
        description="Virgin conductivity curve over temperature.",
    ),
    L2MaterialFieldRequirement(
        path="material_kinetics.state_property_curves.k_char_w_mk",
        description="Char conductivity curve over temperature.",
    ),
    L2MaterialFieldRequirement(
        path="material_kinetics.state_property_curves.cp_virgin_j_kgk",
        description="Virgin specific heat curve over temperature.",
    ),
    L2MaterialFieldRequirement(
        path="material_kinetics.state_property_curves.cp_char_j_kgk",
        description="Char specific heat curve over temperature.",
    ),
    L2MaterialFieldRequirement(
        path="boundary_conditions.emissivity",
        description="Surface emissivity for radiative-equilibrium boundary condition.",
    ),
    L2MaterialFieldRequirement(
        path="boundary_conditions.absorptivity",
        description="Surface absorptivity for radiative-equilibrium boundary condition.",
    ),
    L2MaterialFieldRequirement(
        path="limits.bondline_allowable_temperature_k",
        description="Bondline allowable temperature for sizing closure criterion.",
    ),
)


def required_l2_material_field_paths() -> tuple[str, ...]:
    return tuple(requirement.path for requirement in L2_REQUIRED_FIELD_REQUIREMENTS)


def missing_l2_material_field_paths(material_payload: Mapping[str, Any] | None) -> tuple[str, ...]:
    if not isinstance(material_payload, Mapping):
        return required_l2_material_field_paths()
    missing: list[str] = []
    for requirement in L2_REQUIRED_FIELD_REQUIREMENTS:
        value = _nested_get(material_payload, requirement.path)
        if _is_missing_value(value):
            missing.append(requirement.path)
    return tuple(missing)


def _nested_get(payload: Mapping[str, Any], dotted_path: str) -> Any:
    node: Any = payload
    for part in dotted_path.split("."):
        if not isinstance(node, Mapping) or part not in node:
            return None
        node = node[part]
    return node


def _is_missing_value(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    if isinstance(value, (list, tuple, dict)):
        return len(value) == 0
    return False
