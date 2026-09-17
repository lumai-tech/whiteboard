"""components/comms.py — UHFRadio and SBandTransceiver typed components (SUPPLY-01)."""
from __future__ import annotations

from components.base import Component, UnboundComponentError


class UHFRadio(Component):
    """UHF radio transceiver — typed properties over product.performance.

    Performance keys: avg_power_W, peak_power_W, freq_MHz, tx_power_W_range.
    Keys match data/catalogue/comms/uhf_radios.yaml (Plan 19-03).
    """

    @property
    def avg_power_W(self) -> float:  # noqa: N802
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["avg_power_W"])

    @property
    def peak_power_W(self) -> float:  # noqa: N802
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["peak_power_W"])

    @property
    def freq_MHz(self) -> float:  # noqa: N802
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["freq_MHz"])

    @property
    def tx_power_W(self) -> float:  # noqa: N802
        """Maximum TX power (upper bound of tx_power_W_range)."""
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["tx_power_W_range"][1])


class SBandTransceiver(Component):
    """S-band transceiver — typed properties over product.performance.

    Performance keys: avg_power_W, peak_power_W, freq_MHz, tx_power_W_range.
    Keys match data/catalogue/comms/sband_transceivers.yaml (Plan 19-03).
    """

    @property
    def avg_power_W(self) -> float:  # noqa: N802
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["avg_power_W"])

    @property
    def peak_power_W(self) -> float:  # noqa: N802
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["peak_power_W"])

    @property
    def freq_MHz(self) -> float:  # noqa: N802
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["freq_MHz"])

    @property
    def tx_power_W(self) -> float:  # noqa: N802
        """Maximum TX power (upper bound of tx_power_W_range)."""
        if self.product is None:
            raise UnboundComponentError(f"Component '{self.tag}' has no product bound.")
        return float(self.product.performance["tx_power_W_range"][1])
