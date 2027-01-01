from __future__ import annotations

import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from memory.problem_solving_benchmark import analyze_diagnostics


def _row(run_id: str, sequence: int, payload: dict, sent_at_ms: int) -> dict:
    return {
        "record_id": sequence,
        "agent_id": "minebrain-001",
        "run_id": run_id,
        "sequence": sequence,
        "message_type": "observation",
        "sent_at_ms": sent_at_ms,
        "recorded_at": "2026-12-31T00:00:00+00:00",
        "payload": payload,
    }


def _write_jsonl(archive: zipfile.ZipFile, name: str, rows: list[dict]) -> None:
    archive.writestr(
        name,
        "".join(json.dumps(row, separators=(",", ":")) + "\n" for row in rows),
    )


class ProblemSolvingBenchmarkTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.archive_path = self.root / "diagnostics.zip"
        self.output = self.root / "analysis"
        self.runs = ["run-a", "run-b"]
        self._make_archive()

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _make_archive(self) -> None:
        observations = [
            _row("run-a", 1, {"position": {"x": 0, "y": 64, "z": 0},
                              "environment": {"is_underwater": False}}, 1000),
            _row("run-a", 4, {"position": {"x": 0, "y": 64, "z": 0},
                              "environment": {"is_underwater": False}}, 2000),
            _row("run-a", 9, {"position": {"x": 0, "y": 64, "z": 1},
                              "environment": {"is_underwater": True}}, 3000),
            _row("run-b", 1, {"position": {"x": 0, "y": 64, "z": 0},
                              "environment": {"is_underwater": False}}, 1000),
        ]
        decisions = [
            {"run_id": "run-a", "observation_sequence": 1,
             "action_name": "jump", "action_parameters": {},
             "duration_ticks": 2, "value_estimate": 0.2, "probabilities": []},
            {"run_id": "run-a", "observation_sequence": 4,
             "action_name": "jump", "action_parameters": {},
             "duration_ticks": 2, "value_estimate": 0.1, "probabilities": []},
            {"run_id": "run-a", "observation_sequence": 9,
             "action_name": "gather_resource", "action_parameters": {"target_index": 0},
             "duration_ticks": 1, "value_estimate": 0.4, "probabilities": []},
            {"run_id": "run-b", "observation_sequence": 1,
             "action_name": "jump", "action_parameters": {},
             "duration_ticks": 2, "value_estimate": 0.2, "probabilities": []},
        ]
        events = [
            {"run_id": "run-a", "sequence": 2,
             "payload": {"event_type": "neural_action_attempted", "action_name": "jump"}},
            {"run_id": "run-a", "sequence": 3,
             "payload": {"event_type": "neural_action_outcome", "action_name": "jump", "success": True}},
            {"run_id": "run-a", "sequence": 6,
             "payload": {"event_type": "neural_action_outcome", "action_name": "jump", "success": False}},
        ]
        transitions = [
            {"run_id": "run-a", "observation_sequence": 1, "next_observation_sequence": 4,
             "action_name": "jump", "reward": 0.25, "reward_components": {"discovery": 0.5}},
            {"run_id": "run-a", "observation_sequence": 4, "next_observation_sequence": 9,
             "action_name": "jump", "reward": -0.05, "reward_components": {"step_cost": -0.05}},
        ]
        training_updates = [
            {"run_id": "run-a", "update_count": 2, "total_timesteps": 64,
             "reward_mean": 0.1, "policy_loss": 0.02, "value_loss": 0.03,
             "entropy": 1.2},
        ]
        manifest = {
            "agent_id": "minebrain-001",
            "source": {"commit": "abc123", "model_version": 13, "observation_schema_version": 10},
            "counts": {"observations": 4, "decisions": 4},
        }
        with zipfile.ZipFile(self.archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(manifest))
            _write_jsonl(archive, "observations.jsonl", observations)
            _write_jsonl(archive, "events.jsonl", events)
            _write_jsonl(archive, "decisions.jsonl", decisions)
            _write_jsonl(archive, "transitions.jsonl", transitions)
            _write_jsonl(archive, "training_updates.jsonl", training_updates)

    def test_generates_report_timeline_and_annotation_template(self) -> None:
        before_hash = self.archive_path.read_bytes()
        report = analyze_diagnostics(self.archive_path, self.output)
        self.assertEqual(self.archive_path.read_bytes(), before_hash)
        self.assertEqual(len(report["runs"]), 2)
        run_a = next(run for run in report["runs"] if run["run_id"] == "run-a")
        self.assertEqual(run_a["observation_count"], 3)
        self.assertEqual(run_a["decision_count"], 3)
        self.assertEqual(run_a["action_counts"], {"gather_resource": 1, "jump": 2})
        self.assertEqual(run_a["decision_metrics"]["repeated_adjacent_action_pairs"], 1)
        self.assertEqual(run_a["decision_metrics"]["strategy_switch_count"], 1)
        self.assertEqual(run_a["decision_metrics"]["stationary_same_action_repeat_count"], 1)
        self.assertEqual(run_a["position_metrics"]["horizontal_path_length_blocks"], 1.0)
        self.assertEqual(run_a["position_metrics"]["net_horizontal_displacement_blocks"], 1.0)
        self.assertEqual(run_a["policy_execution_evidence"]["neural_action_attempted_events"], 1)
        self.assertEqual(run_a["policy_execution_evidence"]["outcomes_marked_success"], 1)
        self.assertEqual(run_a["policy_execution_evidence"]["outcomes_marked_failure"], 1)
        self.assertAlmostEqual(run_a["transition_reward_summary"]["sum"], 0.20)
        self.assertEqual(run_a["fluid_true_counts"]["is_underwater"], 1)
        self.assertIsNone(report["evaluator_annotations"])
        self.assertTrue((self.output / "problem-solving-report.md").is_file())
        self.assertTrue((self.output / "problem-solving-report.json").is_file())
        self.assertTrue((self.output / "decision-timeline.csv").is_file())
        template = json.loads((self.output / "annotations.template.json").read_text())
        self.assertEqual({item["run_id"] for item in template["trials"]}, {"run-a", "run-b"})

    def test_evaluator_annotations_are_separate_and_grouped(self) -> None:
        digest = "a" * 64
        annotations_path = self.root / "annotations.json"
        annotations_path.write_text(json.dumps({
            "schema_version": 1,
            "trials": [
                {"run_id": "run-a", "trial_id": "trial-1", "scenario_id": "PS-01",
                 "escaped": True, "escape_observation_sequence": 9,
                 "layout_id": "hole-a", "world_seed": 12345,
                 "independent_baseline": True, "checkpoint_sha256": digest,
                 "memory_snapshot_sha256": "b" * 64},
                {"run_id": "run-b", "trial_id": "trial-2", "scenario_id": "PS-01",
                 "escaped": False, "escape_observation_sequence": None,
                 "layout_id": "hole-a", "world_seed": 12345,
                 "independent_baseline": True, "checkpoint_sha256": digest,
                 "memory_snapshot_sha256": "b" * 64},
            ],
        }), encoding="utf-8")
        report = analyze_diagnostics(
            self.archive_path, self.output, annotations_path=annotations_path
        )
        summary = report["evaluator_annotations"]["scenarios"]["PS-01"]
        self.assertEqual(summary["annotated_trials"], 2)
        self.assertEqual(summary["successful_trials"], 1)
        self.assertEqual(summary["escape_success_rate"], 0.5)
        self.assertTrue(summary["strict_independent_baseline_confirmed"])
        run_a = next(run for run in report["runs"] if run["run_id"] == "run-a")
        self.assertEqual(run_a["evaluator_outcome"]["decisions_to_escape"], 2)

    def test_rejects_annotation_sequence_not_in_observations(self) -> None:
        annotations_path = self.root / "bad-annotations.json"
        annotations_path.write_text(json.dumps({
            "schema_version": 1,
            "trials": [{"run_id": "run-a", "scenario_id": "PS-01",
                        "escaped": True, "escape_observation_sequence": 99}],
        }), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "does not exist"):
            analyze_diagnostics(
                self.archive_path, self.output, annotations_path=annotations_path
            )

    def test_rejects_non_zip_and_missing_archive_entries(self) -> None:
        not_zip = self.root / "not-zip.zip"
        not_zip.write_text("not zip", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "valid ZIP"):
            analyze_diagnostics(not_zip, self.output)
        incomplete = self.root / "incomplete.zip"
        with zipfile.ZipFile(incomplete, "w") as archive:
            archive.writestr("manifest.json", "{}")
        with self.assertRaisesRegex(ValueError, "missing required entries"):
            analyze_diagnostics(incomplete, self.output)

    def test_rejects_malformed_jsonl(self) -> None:
        broken = self.root / "broken.zip"
        with zipfile.ZipFile(self.archive_path) as original, zipfile.ZipFile(
            broken, "w", compression=zipfile.ZIP_DEFLATED
        ) as target:
            for name in original.namelist():
                data = original.read(name)
                if name == "events.jsonl":
                    data = b"{broken json\n"
                target.writestr(name, data)
        with self.assertRaisesRegex(ValueError, "Invalid JSONL"):
            analyze_diagnostics(broken, self.output)


if __name__ == "__main__":
    unittest.main()
