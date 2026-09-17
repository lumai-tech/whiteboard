from __future__ import annotations

import csv
from dataclasses import dataclass
from pathlib import Path

import yaml

from analyses.structures.entry_tps_fidelity import size_insulation_plus_recession_to_bondline_limit


@dataclass(frozen=True)
class PublishedReference:
    peak_heat_rate_w_cm2: float
    total_heat_load_j_cm2: float
    peak_heat_time_s: float
    approximate_thickness_cm: float | None
    approximate_recession_cm: float | None
    approximate_peak_surface_temp_c: float | None


@dataclass(frozen=True)
class MaterialAssumptions:
    density_kg_m3: float
    k_w_mk: float
    cp_j_kgk: float
    h_abl_j_kg: float
    emissivity: float
    recession_threshold_k: float
    initial_thickness_m: float
    max_thickness_m: float


@dataclass(frozen=True)
class PublishedCaseFixture:
    case_id: str
    reference: PublishedReference
    bondline_target_k: float
    digitization_uncertainty_fraction: float
    material: MaterialAssumptions
    time_s: tuple[float, ...]
    heat_rate_w_cm2: tuple[float, ...]


def _fixtures_root() -> Path:
    return Path(__file__).parent / "fixtures" / "tps_validation"


def load_case_fixture(file_name: str) -> PublishedCaseFixture:
    fixture_path = _fixtures_root() / file_name
    payload = yaml.safe_load(fixture_path.read_text(encoding="utf-8"))

    profile = payload["profile"]
    csv_path = fixture_path.parent / str(profile["csv"])
    times: list[float] = []
    heats: list[float] = []
    with csv_path.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        for row in reader:
            times.append(float(row["time_s"]))
            heats.append(float(row["heat_rate_w_cm2"]))

    reference_payload = payload["published_reference"]
    reference = PublishedReference(
        peak_heat_rate_w_cm2=float(reference_payload["peak_heat_rate_w_cm2"]),
        total_heat_load_j_cm2=float(reference_payload["total_heat_load_j_cm2"]),
        peak_heat_time_s=float(reference_payload["peak_heat_time_s"]),
        approximate_thickness_cm=(
            float(reference_payload["approximate_thickness_cm"])
            if "approximate_thickness_cm" in reference_payload
            else float(reference_payload["approximate_no_margin_thickness_cm"])
            if "approximate_no_margin_thickness_cm" in reference_payload
            else None
        ),
        approximate_recession_cm=(
            float(reference_payload["approximate_recession_cm"])
            if "approximate_recession_cm" in reference_payload
            else None
        ),
        approximate_peak_surface_temp_c=(
            float(reference_payload["approximate_peak_surface_temp_c"])
            if "approximate_peak_surface_temp_c" in reference_payload
            else float(reference_payload["approximate_peak_surface_temp_c_at_1p9cm"])
            if "approximate_peak_surface_temp_c_at_1p9cm" in reference_payload
            else None
        ),
    )

    mat = payload["material_assumptions"]
    material = MaterialAssumptions(
        density_kg_m3=float(mat["density_kg_m3"]),
        k_w_mk=float(mat["k_w_mk"]),
        cp_j_kgk=float(mat["cp_j_kgk"]),
        h_abl_j_kg=float(mat["h_abl_j_kg"]),
        emissivity=float(mat["emissivity"]),
        recession_threshold_k=float(mat["recession_threshold_k"]),
        initial_thickness_m=float(mat["initial_thickness_m"]),
        max_thickness_m=float(mat.get("max_thickness_m", 0.12)),
    )

    return PublishedCaseFixture(
        case_id=str(payload["case_id"]),
        reference=reference,
        bondline_target_k=float(payload["bondline_target_k"]),
        digitization_uncertainty_fraction=float(profile["digitization_uncertainty_fraction"]),
        material=material,
        time_s=tuple(times),
        heat_rate_w_cm2=tuple(heats),
    )


def integrated_heat_load_j_cm2(case: PublishedCaseFixture) -> float:
    total = 0.0
    for idx in range(1, len(case.time_s)):
        dt_s = float(case.time_s[idx]) - float(case.time_s[idx - 1])
        if dt_s <= 0.0:
            continue
        q_avg_w_cm2 = 0.5 * (
            float(case.heat_rate_w_cm2[idx]) + float(case.heat_rate_w_cm2[idx - 1])
        )
        total += q_avg_w_cm2 * dt_s
    return total


def peak_time_s(case: PublishedCaseFixture) -> float:
    if not case.heat_rate_w_cm2:
        return 0.0
    idx = max(range(len(case.heat_rate_w_cm2)), key=lambda i: case.heat_rate_w_cm2[i])
    return float(case.time_s[idx])


def run_constant_property_case(case: PublishedCaseFixture):
    heating_w_m2 = tuple(v * 1.0e4 for v in case.heat_rate_w_cm2)
    return size_insulation_plus_recession_to_bondline_limit(
        heating_rate_w_m2=heating_w_m2,
        time_s=case.time_s,
        density_kg_m3=case.material.density_kg_m3,
        k_w_mk=case.material.k_w_mk,
        cp_j_kgk=case.material.cp_j_kgk,
        target_peak_backface_k=case.bondline_target_k,
        initial_thickness_m=case.material.initial_thickness_m,
        min_thickness_m=0.002,
        max_thickness_m=case.material.max_thickness_m,
        h_abl_j_kg=case.material.h_abl_j_kg,
        recession_threshold_k=case.material.recession_threshold_k,
        surface_emissivity=case.material.emissivity,
        max_iterations=40,
    )
