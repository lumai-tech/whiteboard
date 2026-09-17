"""components/ — Typed vehicle subsystem components (Phase 19, SUPPLY-01).

Import DAG: core/ and supply/ are siblings; components/ imports neither at
runtime. supply.base.Product is referenced only under TYPE_CHECKING in
components/base.py.
"""
from components.base import Component, UnboundComponentError

__all__ = ["Component", "UnboundComponentError"]
