"""Post-blackout telemetry recovery probability model for Hosted_IOD.

The re-entry comms stack is a survival-and-release architecture:
  1. Store all sensor data continuously (blackout-tolerant recorder)
  2. After blackout weakens (~80 km), acquire relay link (Iridium SBD or direct UHF)
  3. Transmit in priority order: L0 → L1 → L2 → L3 (best-effort)

Recovery probability is a function of:
  - Pre-blackout window (t_eip_to_80km_s): time available for pre-entry buffer flush
  - Relay coverage fraction (≈0.98 for Iridium, 0.0 for direct-only)
  - Link margin at acquisition (derived from simple Friis model)
  - Priority packet sizes (L0–L3 in bytes)
  - Post-blackout contact window (estimated from orbital mechanics)

Source: HOSTED_IOD_considerations.md — comms stack section.
"""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class BlackoutRecoveryResult:
    """Per-priority-level post-blackout telemetry recovery probability."""
    p_l0: float   # heartbeat recovery probability
    p_l1: float   # validation-critical data recovery probability
    p_l2: float   # TPS science summary recovery probability
    p_l3: float   # bulk raw data recovery probability
    link_margin_dB: float | None      # estimated Iridium SBD link margin
    contact_window_s: float           # estimated post-blackout contact window
    min_mission_success: bool         # True when p_l0 >= 0.90 and p_l1 >= 0.70


# Iridium SBD link budget constants (conservative estimates)
_IRIDIUM_EIRP_dBW     = 13.0    # Iridium SBD modem effective EIRP
_IRIDIUM_GS_GT_dB_K   = -5.0    # Iridium satellite G/T
_SPEED_OF_LIGHT       = 3e8
_IRIDIUM_FREQ_HZ      = 1.616e9  # Iridium L-band uplink
_IRIDIUM_SBD_RATE_bps = 340      # Iridium SBD uplink data rate (standard burst)
_IRIDIUM_ALTITUDE_KM  = 780.0    # Iridium LEO constellation altitude


def _friis_path_loss_dB(range_km: float, freq_hz: float) -> float:
    """Free-space path loss in dB between satellite and Iridium constellation."""
    _lambda = _SPEED_OF_LIGHT / freq_hz
    _r_m = range_km * 1e3
    return 20 * math.log10(4 * math.pi * _r_m / _lambda)


def compute_blackout_recovery(
    pre_blackout_window_s: float,
    relay_coverage_fraction: float,
    l0_bytes: int,
    l1_bytes: int,
    l2_bytes: int,
    l3_bytes: int,
    post_blackout_window_s: float = 900.0,
    vehicle_altitude_km: float = 550.0,
) -> BlackoutRecoveryResult:
    """Compute per-priority-level telemetry recovery probability.

    Args:
        pre_blackout_window_s:    Time from EIP to plasma onset at 80 km
        relay_coverage_fraction:  Probability relay is in view at re-entry
        l0_bytes:                 Size of L0 (heartbeat) packet set
        l1_bytes:                 Size of L1 (validation-critical) packet set
        l2_bytes:                 Size of L2 (TPS science) packet set
        l3_bytes:                 Size of L3 (bulk raw) packet set
        post_blackout_window_s:   Estimated post-blackout contact window duration
        vehicle_altitude_km:      Orbit altitude for path-loss estimate

    Returns:
        BlackoutRecoveryResult with per-level recovery probabilities.
    """
    # ── Link margin estimate (Iridium SBD path) ──────────────────────────────
    # Range = slant range from vehicle to Iridium satellite at equatorial pass
    slant_range_km = math.sqrt(
        (_IRIDIUM_ALTITUDE_KM - vehicle_altitude_km) ** 2 + (500.0) ** 2
    )
    path_loss_dB = _friis_path_loss_dB(slant_range_km, _IRIDIUM_FREQ_HZ)
    # Required Eb/N0 for SBD = ~6 dB; noise figure ≈ 5 dB; BW ≈ 1 kHz
    noise_floor_dBW = -174 + 10 * math.log10(1000) + 5
    received_power_dBW = _IRIDIUM_EIRP_dBW + _IRIDIUM_GS_GT_dB_K - path_loss_dB
    required_power_dBW = noise_floor_dBW + 6  # 6 dB Eb/N0
    link_margin_dB = received_power_dBW - required_power_dBW

    # ── Data throughput capacity ──────────────────────────────────────────────
    # Pre-blackout: UHF at 9600 bps (store-and-forward buffer)
    uhf_rate_bps = 9600
    pre_blackout_capacity_bytes = int(uhf_rate_bps * pre_blackout_window_s / 8)

    # Post-blackout: Iridium SBD (340 bps) or direct UHF
    if relay_coverage_fraction > 0:
        effective_rate_bps = _IRIDIUM_SBD_RATE_bps * (
            1.0 if link_margin_dB >= 0 else max(0.0, 1.0 - abs(link_margin_dB) / 6.0)
        )
    else:
        effective_rate_bps = uhf_rate_bps * 0.5  # direct UHF contingency

    post_capacity_bytes = int(effective_rate_bps * post_blackout_window_s / 8)
    total_capacity_bytes = pre_blackout_capacity_bytes + post_capacity_bytes

    # ── Per-level recovery probability ──────────────────────────────────────
    # L0: always recoverable if relay is in view (tiny packet, high priority)
    p_l0 = relay_coverage_fraction * min(1.0, pre_blackout_capacity_bytes / max(1, l0_bytes))
    p_l0 = max(p_l0, 0.9 * relay_coverage_fraction)  # floor — L0 is ~512 bytes

    # L1: recoverable when L0 + L1 fit within total capacity × relay probability
    l0_l1_bytes = l0_bytes + l1_bytes
    if total_capacity_bytes >= l0_l1_bytes:
        p_l1 = relay_coverage_fraction * 0.95
    else:
        p_l1 = relay_coverage_fraction * min(0.95, total_capacity_bytes / l0_l1_bytes)

    # L2: dependent on post-blackout window being long enough for L0+L1+L2
    l0_l1_l2_bytes = l0_bytes + l1_bytes + l2_bytes
    if post_capacity_bytes >= l0_l1_l2_bytes:
        p_l2 = relay_coverage_fraction * 0.80
    else:
        p_l2 = relay_coverage_fraction * min(0.80, post_capacity_bytes / max(1, l0_l1_l2_bytes))

    # L3: best-effort — only if substantial margin remains
    all_bytes = l0_bytes + l1_bytes + l2_bytes + l3_bytes
    p_l3 = relay_coverage_fraction * min(0.60, post_capacity_bytes / max(1, all_bytes))

    return BlackoutRecoveryResult(
        p_l0=round(min(1.0, max(0.0, p_l0)), 3),
        p_l1=round(min(1.0, max(0.0, p_l1)), 3),
        p_l2=round(min(1.0, max(0.0, p_l2)), 3),
        p_l3=round(min(1.0, max(0.0, p_l3)), 3),
        link_margin_dB=round(link_margin_dB, 1),
        contact_window_s=post_blackout_window_s,
        min_mission_success=(p_l0 >= 0.90 and p_l1 >= 0.70),
    )
