from __future__ import annotations

from collections.abc import Iterable

from process.platform.types import AnalysisModule


class AnalysisRegistry:
    def __init__(self, modules: Iterable[AnalysisModule] = ()) -> None:
        self._modules: dict[str, AnalysisModule] = {}
        self._outputs: dict[str, str] = {}
        for module in modules:
            self.register(module)

    def register(self, module: AnalysisModule) -> None:
        module_id = module.spec.id
        if module_id in self._modules:
            raise ValueError(f"duplicate analysis module id: {module_id}")
        for output in module.spec.outputs:
            if output in self._outputs:
                existing = self._outputs[output]
                raise ValueError(
                    f"duplicate provider for output {output!r}: "
                    f"{existing!r} and {module_id!r}"
                )
        self._modules[module_id] = module
        for output in module.spec.outputs:
            self._outputs[output] = module_id

    def get(self, module_id: str) -> AnalysisModule:
        try:
            return self._modules[module_id]
        except KeyError as exc:
            raise KeyError(f"analysis module not registered: {module_id}") from exc

    def provider_for(self, output: str) -> AnalysisModule:
        module_id = self._outputs.get(output)
        if module_id is None:
            raise KeyError(f"no analysis module provides output: {output}")
        return self.get(module_id)

    def provides(self, output: str) -> bool:
        return output in self._outputs

    def selected(self, module_ids: Iterable[str]) -> list[AnalysisModule]:
        return [self.get(module_id) for module_id in module_ids]

    @property
    def module_ids(self) -> list[str]:
        return sorted(self._modules)
