from __future__ import annotations

import math
from collections.abc import Callable

from analyses.types import CommsResult

# Link-type validation (PHYS-34). UHF for Stage-Ride (low data rate); S-band for Free-Flyer.
_VALID_LINK_TYPES = ("uhf", "sband")
_C_M_S = 2.99792458e8           # m/s — speed of light
_BOLTZMANN_DBW_HZ_K = -228.6    # 10*log10(k_B), Boltzmann constant in dBW/Hz/K (link-budget standard form)

# Phase 26 / STEP2-09 (D-18) — link_margin SSD impl-margin convention.
_QPSK_EB_N0_REQ_DB: float = 10.0   # QPSK BER ~1e-6 theoretical threshold
_SSD_IMPL_MARGIN_DB: float = 3.0   # SSD/SMAD implementation loss convention

# Phase 26 / D-24 — UHF centre frequency constant (CID-09 view-side swap).
# Amateur/CubeSat UHF allocation; ITU Space Operations is 401-402 MHz.
UHF_CENTRE_FREQ_MHZ: float = 437.0


def select_comms(link_type: str, catalogue: list[dict[str, object]]) -> CommsResult:
    """Select comms subsystem from catalogue by link type. PHYS-34.

    Filters the passed-in catalogue (typically loaded from
    data/comms_components.yaml in Phase 6) by link_type key, selects the
    FIRST matching entry, and returns CommsResult.

    Catalogue entry schema (each dict in `catalogue`):
      - "link_type" (str): "uhf" | "sband"
      - "mass_kg" (float)
      - "avg_power_W" (float)
      - "peak_power_W" (float)
      - "freq_MHz" (float)
      - "trl" (int)
      - "name" (str): component name

    DB/KB separation rule: this function MUST NOT open files. Caller
    (process/run.py) loads YAML and passes the dict list as `catalogue`.

    Parameters
    ----------
    link_type:
        "uhf" (Stage-Ride) or "sband" (Free-Flyer).
    catalogue:
        List of catalogue entries (Phase 6 deliverable).

    Returns
    -------
    CommsResult

    Raises
    ------
    ValueError
        If link_type is not in _VALID_LINK_TYPES, or if no catalogue entry matches.
    """
    if link_type not in _VALID_LINK_TYPES:
        raise ValueError(
            f"comms.select_comms: link_type={link_type!r} must be one of {_VALID_LINK_TYPES}"
        )
    for entry in catalogue:
        if entry.get("link_type") == link_type:
            return CommsResult(
                mass_kg=float(entry.get("mass_kg", 0.0)),  # type: ignore[arg-type]
                avg_power_W=float(entry.get("avg_power_W", 0.0)),  # type: ignore[arg-type]
                peak_power_W=float(entry.get("peak_power_W", 0.0)),  # type: ignore[arg-type]
                freq_MHz=float(entry.get("freq_MHz", 0.0)),  # type: ignore[arg-type]
                trl=int(entry.get("trl", 0)),  # type: ignore[call-overload]
                component_name=str(entry.get("name", "unnamed")),
            )
    raise ValueError(
        f"comms.select_comms: no catalogue entry found for link_type={link_type!r} "
        f"(catalogue has {len(catalogue)} entries)"
    )


def link_margin(
    freq_MHz: float,  # noqa: N803  # MHz = Megahertz frequency unit
    range_km: float,
    eirp_dBW: float,  # noqa: N803  # dBW = decibel-Watts EIRP unit
    gt_dB_K: float,  # noqa: N803  # dB/K = receiver figure-of-merit (G/T) unit
    data_rate_bps: float,
    eb_n0_req_dB: float = _QPSK_EB_N0_REQ_DB,  # noqa: N803  # Eb/N0 = energy-per-bit to noise density
    impl_margin_dB: float = _SSD_IMPL_MARGIN_DB,  # noqa: N803  # SSD impl margin convention
) -> float:
    """Compute link margin in dB for a circular-orbit downlink. PHYS-34.

    Closed-form free-space-path-loss + standard CNR + Eb/N0 model:
        FSPL_dB   = 20 * log10(4 * pi * R_m * f_Hz / c)
        EbN0_dB   = EIRP - FSPL + G/T - 10*log10(R_b) - k_dB
        margin_dB = EbN0_dB - eb_n0_req_dB - impl_margin_dB

    Where:
        R_m  = range_km * 1000
        f_Hz = freq_MHz * 1e6
        R_b  = data_rate_bps
        k_dB = -228.6 dBW/Hz/K (Boltzmann constant in link-budget form)

    Phase 26 / D-18: the SSD-convention implementation margin (default 3.0 dB)
    tightens all call sites by 3 dB versus the pre-fix behaviour. Override
    `impl_margin_dB=0.0` for the legacy un-margined computation.

    Returns the link margin in dB. Positive => feasible link, negative
    => insufficient. The Eb/N0 threshold defaults to 10 dB (QPSK BER ~1e-6,
    pre-phase-0 fidelity); adjust per FEC scheme via `eb_n0_req_dB` kwarg.

    Parameters
    ----------
    freq_MHz:
        Carrier centre frequency, MHz.
    range_km:
        Slant range to ground station, km (use orbit altitude as
        zenith-pass approximation).
    eirp_dBW:
        Transmitter EIRP, dBW (10*log10(P_W) + antenna_gain_dBi).
    gt_dB_K:
        Receiver figure of merit, dB/K (ground station G/T).
    data_rate_bps:
        Link data rate, bits per second (> 0).
    eb_n0_req_dB:
        Required Eb/N0 for target BER, dB (default 10.0 = QPSK BER ~1e-6).
    impl_margin_dB:
        SSD/SMAD-convention implementation margin, dB (default 3.0).
        Set to 0.0 for the legacy un-margined computation.

    Returns
    -------
    float
        Link margin, dB.
    """
    if data_rate_bps <= 0.0:
        raise ValueError(f"comms.link_margin: data_rate_bps must be > 0 (got {data_rate_bps})")
    R_m = range_km * 1000.0  # noqa: N806  # R = range symbol; m = metres
    f_Hz = freq_MHz * 1e6  # noqa: N806  # f = frequency symbol; Hz = Hertz
    FSPL_dB = 20.0 * math.log10(4.0 * math.pi * R_m * f_Hz / _C_M_S)  # noqa: N806  # FSPL = free-space path loss; dB = decibels
    EbN0_dB = eirp_dBW - FSPL_dB + gt_dB_K - 10.0 * math.log10(data_rate_bps) - _BOLTZMANN_DBW_HZ_K  # noqa: N806  # Eb/N0 = energy-per-bit to noise density; dB = decibels
    return EbN0_dB - eb_n0_req_dB - impl_margin_dB


def link_budget(
    tx_power_dBW: float,
    tx_gain_dBi: float,
    rx_gain_dBi: float,
    noise_temp_K: float,
    frequency_Hz: float,
    slant_range_m: float,
    bandwidth_Hz: float,
    polarisation_loss_dB: float = 3.0,
    pointing_loss_dB: float = 0.5,
    atm_loss_dB: float = 0.1,
    rain_loss_dB: float = 0.0,
) -> float:
    """Returns C/N downlink margin (dB) per Underwood (2021) full RF link equation.

    G/T note: g_over_t = rx_gain_dBi - 10*log10(noise_temp_K) in dBK⁻¹ — this is
    a figure of merit, NOT G divided by T numerically (Underwood 2021 §3.2).

    Polarisation loss of 3 dB is mandatory for linear (spacecraft) + circular (ground
    station) polarisation mismatch. Not optional.

    Parameters
    ----------
    tx_power_dBW:
        Transmitter output power, dBW (= 10*log10(P_W)).
    tx_gain_dBi:
        Transmitter antenna gain, dBi.
    rx_gain_dBi:
        Receiver (ground station) antenna gain, dBi.
    noise_temp_K:
        System noise temperature at LNA input, Kelvin.
    frequency_Hz:
        Carrier frequency, Hz.
    slant_range_m:
        Slant range to ground station, metres.
    bandwidth_Hz:
        Channel bandwidth, Hz (NOT data rate).
    polarisation_loss_dB:
        Polarisation mismatch loss, dB (default 3.0 — linear SC + circular GS, D-03).
    pointing_loss_dB:
        Off-boresight pointing loss, dB (default 0.5 — omni antenna).
    atm_loss_dB:
        Tropospheric absorption loss, dB (default 0.1 — UHF; use 0.3 for S-band).
    rain_loss_dB:
        Rain fade margin, dB (default 0.0 — not included at pre-phase-0 fidelity).

    Returns
    -------
    float
        C/N downlink margin, dB. Positive = feasible link.
    """
    if noise_temp_K <= 0.0:
        raise ValueError(
            f"comms.link_budget: noise_temp_K must be > 0 (got {noise_temp_K})"
        )
    if bandwidth_Hz <= 0.0:
        raise ValueError(
            f"comms.link_budget: bandwidth_Hz must be > 0 (got {bandwidth_Hz})"
        )
    eirp_dBW = tx_power_dBW + tx_gain_dBi  # noqa: N806  # EIRP = effective isotropic radiated power
    fsl_dB = 20.0 * math.log10(4.0 * math.pi * slant_range_m * frequency_Hz / _C_M_S)  # noqa: N806  # FSL = free-space loss
    la_dB = atm_loss_dB + pointing_loss_dB + polarisation_loss_dB + rain_loss_dB  # noqa: N806  # La = aggregate losses
    g_over_t = rx_gain_dBi - 10.0 * math.log10(noise_temp_K)   # dBK⁻¹ — NOT G÷T_s (Underwood 2021)
    c_over_n = eirp_dBW - (fsl_dB + la_dB) + g_over_t - _BOLTZMANN_DBW_HZ_K - 10.0 * math.log10(bandwidth_Hz)
    return c_over_n


AVAILABLE_METHODS: dict[str, Callable[..., object]] = {
    "select_comms": select_comms,
    "link_margin": link_margin,
    "link_budget": link_budget,
}
