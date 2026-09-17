from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from schema.analysis_contracts import AnalysisResultRecord, ResultStorePayload


class ResultStore:
    def __init__(
        self,
        *,
        run_metadata: dict[str, Any] | None = None,
        stack_metadata: dict[str, Any] | None = None,
    ) -> None:
        self.run_metadata = run_metadata or {}
        self.stack_metadata = stack_metadata or {}
        self._records: dict[str, AnalysisResultRecord] = {}
        self.warnings: list[str] = []
        self.errors: list[str] = []

    @property
    def records(self) -> list[AnalysisResultRecord]:
        return list(self._records.values())

    def add(self, record: AnalysisResultRecord) -> None:
        if record.id in self._records:
            raise ValueError(f"duplicate result id: {record.id}")
        self._records[record.id] = record

    def replace_record_group(
        self,
        *,
        prefix: str,
        records: list[AnalysisResultRecord],
        run_metadata_updates: dict[str, Any] | None = None,
    ) -> None:
        """Replace one namespaced record group as one in-memory transaction.

        All identifiers are checked before the store or metadata is changed, so a
        failed replacement cannot leave a partial mixed-run group visible.
        """
        if not prefix:
            raise ValueError("record-group prefix must not be empty")
        if not records or any(not record.id.startswith(prefix) for record in records):
            raise ValueError("replacement records must be a non-empty group beneath the declared prefix")
        replacement_ids = [record.id for record in records]
        if len(set(replacement_ids)) != len(replacement_ids):
            raise ValueError("replacement record group contains duplicate result IDs")
        next_records = {
            record_id: record
            for record_id, record in self._records.items()
            if not record_id.startswith(prefix)
        }
        conflicting_ids = sorted(set(replacement_ids) & set(next_records))
        if conflicting_ids:
            raise ValueError(f"replacement record group conflicts with retained IDs: {conflicting_ids}")
        next_records.update({record.id: record for record in records})
        next_metadata = dict(self.run_metadata)
        if run_metadata_updates:
            next_metadata.update(run_metadata_updates)
        self._records = next_records
        self.run_metadata = next_metadata

    def get(self, result_id: str) -> AnalysisResultRecord | None:
        return self._records.get(result_id)

    def has(self, result_id: str) -> bool:
        return result_id in self._records

    def require(self, result_id: str) -> AnalysisResultRecord:
        record = self.get(result_id)
        if record is None:
            raise KeyError(f"result not found: {result_id}")
        return record

    def find_by_module(self, module_id: str) -> AnalysisResultRecord | None:
        for record in self._records.values():
            if record.module_id == module_id:
                return record
        return None

    def payload(self) -> ResultStorePayload:
        return ResultStorePayload(
            run_metadata=self.run_metadata,
            stack_metadata=self.stack_metadata,
            results=self.records,
            warnings=self.warnings,
            errors=self.errors,
        )

    def write_json(self, path: Path | str) -> None:
        target = Path(path)
        target.parent.mkdir(parents=True, exist_ok=True)
        payload = self.payload().model_dump(mode="json")
        target.write_text(json.dumps(payload, indent=2, sort_keys=True))

    @classmethod
    def load_json(cls, path: Path | str) -> ResultStore:
        payload = ResultStorePayload.model_validate_json(Path(path).read_text())
        store = cls(
            run_metadata=payload.run_metadata,
            stack_metadata=payload.stack_metadata,
        )
        store.warnings.extend(payload.warnings)
        store.errors.extend(payload.errors)
        for record in payload.results:
            store.add(record)
        return store
