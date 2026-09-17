from __future__ import annotations

from pathlib import Path

from process.platform.result_store import ResultStore
import process.platform_profile as platform_profile


def test_parse_scenario_sequence_accepts_scenario_keys() -> None:
    scenarios = platform_profile.parse_scenario_sequence(
        " bus_capsule_return:pioneer , hosted_reentry:data_only "
    )
    assert scenarios == [
        ("bus_capsule_return", "pioneer"),
        ("hosted_reentry", "data_only"),
    ]


def test_parse_scenario_sequence_raises_for_invalid_input() -> None:
    try:
        platform_profile.parse_scenario_sequence("hosted_reentry")
    except ValueError as exc:
        assert "slug:configuration" in str(exc)
    else:
        raise AssertionError("expected ValueError for empty concept sequence")


def test_build_scenario_profile_aggregates_module_timing(tmp_path: Path) -> None:
    class _StubRunner:
        def __init__(self) -> None:
            self.calls = 0

        def run(
            self,
            mission_path: Path,
            stack_path: Path,
            selection: dict[str, str | None],
        ) -> ResultStore:
            self.calls += 1
            store = ResultStore(
                run_metadata={
                    "selected_scenario": {
                        "slug": str(selection["scenario_slug"]),
                        "configuration": str(selection["scenario_configuration"]),
                    },
                    "selected_concept": f"concept_{self.calls}",
                    "execution_profile": {
                        "total_ms": 100 + self.calls,
                        "module_count": 2,
                        "module_timings": [
                            {"module_id": "mission.entry_trajectory.low", "elapsed_ms": 70 + self.calls},
                            {"module_id": "safety.reentry_dispersion.low", "elapsed_ms": 20 + self.calls},
                        ],
                        "top_modules": [
                            {"module_id": "mission.entry_trajectory.low", "elapsed_ms": 70 + self.calls},
                        ],
                    },
                },
                stack_metadata={"name": "default"},
            )
            return store

    runner = _StubRunner()
    payload = platform_profile.build_scenario_profile(
        runner=runner,  # type: ignore[arg-type]
        mission_path=tmp_path / "MISSION.yaml",
        stack_path=tmp_path / "stack.yaml",
        scenarios=[
            ("bus_capsule_return", "pioneer"),
            ("hosted_reentry", "data_only"),
        ],
        top_modules=2,
    )

    assert payload["run_count"] == 2
    assert len(payload["runs"]) == 2
    assert payload["runs"][0]["selection"]["scenario_slug"] == "bus_capsule_return"
    assert payload["runs"][1]["selection"]["scenario_slug"] == "hosted_reentry"
    assert payload["runs"][0]["selected_scenario"] == {
        "slug": "bus_capsule_return",
        "configuration": "pioneer",
    }
    aggregate = payload["aggregate_top_modules"]
    assert aggregate[0]["module_id"] == "mission.entry_trajectory.low"
    assert aggregate[0]["elapsed_ms"] > aggregate[1]["elapsed_ms"]


def test_summarize_profile_includes_scenarios_and_aggregate_line() -> None:
    payload = {
        "run_count": 1,
        "runs": [
            {
                "index": 1,
                "selected_scenario": {
                    "slug": "bus_capsule_return",
                    "configuration": "pioneer",
                },
                "wall_elapsed_ms": 4123,
                "execution_profile": {"total_ms": 3999},
                "top_modules": [
                    {"module_id": "mission.entry_trajectory.low", "elapsed_ms": 2110},
                ],
            }
        ],
        "aggregate_top_modules": [
            {"module_id": "mission.entry_trajectory.low", "elapsed_ms": 2110},
        ],
    }
    lines = platform_profile.summarize_profile(payload, top_modules=2)
    assert any("bus_capsule_return:pioneer" in line for line in lines)
    assert any("aggregate_top=" in line for line in lines)
