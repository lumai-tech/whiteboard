"""Runtime mode ownership for process orchestration paths.

Centralizes the segment-walker mode toggle used by run/sweep/kernel modules.
Default remains segment walker for current Make-driven runtime behavior.
"""

from __future__ import annotations

# Single source of truth for runtime mode selection.
USE_SEGMENT_WALKER: bool = True
