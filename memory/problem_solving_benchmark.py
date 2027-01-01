"""Read-only analysis of MINEBRAIN diagnostic ZIPs for obstacle-solving studies.

The analyzer never connects to Minecraft or changes a policy, checkpoint, database,
or diagnostic archive. Evaluator annotations are loaded separately after a trial and
are never inserted into agent observations or reward data.
"""
from __future__ import annotations

import argparse
import csv
from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import statistics
import sys
from typing import Any, Iterable
import zipfile

from brain.actions import ACTION_NAMES

ANALYZER_VERSION = "1.0"
ANNOTATION_SCHEMA_VERSION = 1
STATIONARY_DISTANCE_BLOCKS = 0.20
REQUIRED_ARCHIVE_FILES = {
    "manifest.json",
    "observations.jsonl",
    "events.jsonl",
    "decisions.jsonl",
    "transitions.jsonl",
    "training_updates.jsonl",
}
FLUID_FIELDS = (
    "is_in_water",
    "is_underwater",
    "nearby_water_fraction",
    "is_in_lava",
    "eyes_in_lava",
    "nearby_lava_fraction",
    "fluid_sample_coverage",
)


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _positive_int(value: Any, field: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{field} must be a positive integer.")
    return value


def _object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _jsonable(value: Any) -> Any:
    return value if isinstance(value, (dict, list, str, int, float, bool)) or value is None else str(value)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _jsonl_rows(archive: zipfile.ZipFile, name: str) -> Iterable[dict[str, Any]]:
    try:
        stream = archive.open(name, "r")
    except KeyError as error:
        raise ValueError(f"Diagnostic ZIP is missing required file {name!r}.") from error
    with stream:
        for line_number, raw_line in enumerate(stream, 1):
            if not raw_line.strip():
                continue
            try:
                row = json.loads(raw_line)
            except (UnicodeDecodeError, json.JSONDecodeError) as error:
                raise ValueError(
                    f"Invalid JSONL in {name!r} at line {line_number}: {error}"
                ) from error
            if not isinstance(row, dict):
                raise ValueError(
                    f"Expected a JSON object in {name!r} at line {line_number}."
                )
            yield row


def _position(payload: dict[str, Any]) -> tuple[float, float, float] | None:
    position = payload.get("position")
    if not isinstance(position, dict):
        return None
    values = tuple(_finite(position.get(axis)) for axis in ("x", "y", "z"))
    if any(value is None for value in values):
        return None
    return values  # type: ignore[return-value]


def _load_manifest(archive: zipfile.ZipFile) -> dict[str, Any]:
    try:
        raw = archive.read("manifest.json")
    except KeyError as error:
        raise ValueError("Diagnostic ZIP is missing manifest.json.") from error
    try:
        manifest = json.loads(raw)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError(f"Invalid manifest.json: {error}") from error
    if not isinstance(manifest, dict):
        raise ValueError("manifest.json must contain a JSON object.")
    return manifest


def _new_run(run_id: str) -> dict[str, Any]:
    return {
        "run_id": run_id,
        "observation_count": 0,
        "decision_count": 0,
        "event_count": 0,
        "transition_count": 0,
        "training_update_count": 0,
        "action_counts": Counter(),
        "event_type_counts": Counter(),
        "policy_attempt_event_count": 0,
        "policy_outcome_event_count": 0,
        "policy_outcome_success_count": 0,
        "policy_outcome_failure_count": 0,
        "transition_reward_sum": 0.0,
        "transition_reward_count": 0,
        "transition_reward_mean": None,
        "reward_component_sums": Counter(),
        "training_update_latest": None,
        "first_observation_ms": None,
        "last_observation_ms": None,
        "duration_seconds": None,
        "position_observation_count": 0,
        "positions_by_sequence": {},
        "observation_sequences": set(),
        "horizontal_path_length": 0.0,
        "net_horizontal_displacement": None,
        "first_position": None,
        "last_position": None,
        "initial_observation_sha256": None,
        "fluid_field_present_counts": Counter(),
        "fluid_true_counts": Counter(),
        "decision_rows": [],
        "repeated_adjacent_action_pairs": 0,
        "strategy_switch_count": 0,
        "stationary_same_action_repeat_count": 0,
        "selected_action_parameter_repeat_count": 0,
        "selected_action_entropy_bits": 0.0,
    }


def _ensure_run(runs: dict[str, dict[str, Any]], run_id: Any) -> dict[str, Any]:
    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError(f"Diagnostic row has invalid run_id: {run_id!r}.")
    run_id = run_id.strip()
    if run_id not in runs:
        runs[run_id] = _new_run(run_id)
    return runs[run_id]


def _load_decisions(
    archive: zipfile.ZipFile, runs: dict[str, dict[str, Any]]
) -> dict[str, set[int]]:
    decision_sequences: dict[str, set[int]] = defaultdict(set)
    for row in _jsonl_rows(archive, "decisions.jsonl"):
        metrics = _ensure_run(runs, row.get("run_id"))
        sequence = _positive_int(row.get("observation_sequence"), "decision.observation_sequence")
        action = row.get("action_name")
        if not isinstance(action, str) or not action.strip():
            raise ValueError(f"Decision in run {metrics['run_id']!r} has invalid action_name.")
        if sequence in decision_sequences[metrics["run_id"]]:
            raise ValueError(
                f"Run {metrics['run_id']!r} has duplicate decisions for observation {sequence}."
            )
        parameters = row.get("action_parameters", {})
        if not isinstance(parameters, dict):
            parameters = {}
        probabilities = row.get("probabilities")
        selected_probability = None
        if isinstance(probabilities, list) and action in ACTION_NAMES:
            index = ACTION_NAMES.index(action)
            if index < len(probabilities):
                selected_probability = _finite(probabilities[index])
        metrics["decision_rows"].append({
            "observation_sequence": sequence,
            "action_name": action.strip(),
            "action_parameters": _jsonable(parameters),
            "value_estimate": _finite(row.get("value_estimate")),
            "duration_ticks": row.get("duration_ticks"),
            "selected_action_probability": selected_probability,
        })
        decision_sequences[metrics["run_id"]].add(sequence)
        metrics["decision_count"] += 1
        metrics["action_counts"][action.strip()] += 1
    return decision_sequences



def _finalize_decision_metrics(runs: dict[str, dict[str, Any]]) -> None:
    """Compute action-sequence metrics after observation positions are available."""
    for metrics in runs.values():
        rows = metrics["decision_rows"]
        rows.sort(key=lambda item: item["observation_sequence"])
        adjacent = max(0, len(rows) - 1)
        for previous, current in zip(rows, rows[1:]):
            if previous["action_name"] == current["action_name"]:
                metrics["repeated_adjacent_action_pairs"] += 1
                prev_pos = metrics["positions_by_sequence"].get(previous["observation_sequence"])
                curr_pos = metrics["positions_by_sequence"].get(current["observation_sequence"])
                if prev_pos is not None and curr_pos is not None:
                    if math.dist(prev_pos, curr_pos) <= STATIONARY_DISTANCE_BLOCKS:
                        metrics["stationary_same_action_repeat_count"] += 1
            else:
                metrics["strategy_switch_count"] += 1
            if (
                previous["action_name"] == current["action_name"]
                and previous["action_parameters"] == current["action_parameters"]
            ):
                metrics["selected_action_parameter_repeat_count"] += 1
        total = sum(metrics["action_counts"].values())
        if total:
            entropy = 0.0
            for count in metrics["action_counts"].values():
                probability = count / total
                entropy -= probability * math.log2(probability)
            metrics["selected_action_entropy_bits"] = entropy

def _load_observations(
    archive: zipfile.ZipFile,
    runs: dict[str, dict[str, Any]],
    decision_sequences: dict[str, set[int]],
) -> None:
    previous_valid_position: dict[str, tuple[int, tuple[float, float, float]]] = {}
    previous_observation_sequence: dict[str, int] = {}
    for row in _jsonl_rows(archive, "observations.jsonl"):
        run_id = row.get("run_id")
        metrics = _ensure_run(runs, run_id)
        sequence = _positive_int(row.get("sequence"), "observation.sequence")
        if sequence in metrics["observation_sequences"]:
            raise ValueError(f"Run {run_id!r} has duplicate observation sequence {sequence}.")
        if run_id in previous_observation_sequence and sequence <= previous_observation_sequence[run_id]:
            raise ValueError(
                f"Observations for run {run_id!r} are not in strictly increasing sequence order."
            )
        previous_observation_sequence[run_id] = sequence
        metrics["observation_sequences"].add(sequence)
        metrics["observation_count"] += 1
        sent_at_ms = _finite(row.get("sent_at_ms"))
        if sent_at_ms is not None:
            sent_at_ms = int(sent_at_ms)
            first = metrics["first_observation_ms"]
            last = metrics["last_observation_ms"]
            metrics["first_observation_ms"] = sent_at_ms if first is None else min(first, sent_at_ms)
            metrics["last_observation_ms"] = sent_at_ms if last is None else max(last, sent_at_ms)

        payload = _object(row.get("payload"))
        if metrics["initial_observation_sha256"] is None:
            canonical_payload = json.dumps(
                payload, ensure_ascii=False, sort_keys=True,
                separators=(",", ":"), allow_nan=False,
            )
            metrics["initial_observation_sha256"] = hashlib.sha256(
                canonical_payload.encode("utf-8")
            ).hexdigest()
        position = _position(payload)
        if position is not None:
            metrics["position_observation_count"] += 1
            if metrics["first_position"] is None:
                metrics["first_position"] = position
            if run_id in previous_valid_position:
                previous_sequence, previous_position = previous_valid_position[run_id]
                # The JSONL contains observations only; event records may occupy
                # sequence numbers between these observations. Sum adjacent rows
                # in the observation stream, not adjacent global record numbers.
                metrics["horizontal_path_length"] += math.hypot(
                    position[0] - previous_position[0],
                    position[2] - previous_position[2],
                )
            previous_valid_position[run_id] = (sequence, position)
            metrics["last_position"] = position
            if sequence in decision_sequences.get(run_id, set()):
                metrics["positions_by_sequence"][sequence] = position
        else:
            previous_valid_position.pop(run_id, None)

        environment = _object(payload.get("environment"))
        for field in FLUID_FIELDS:
            value = environment.get(field, payload.get(field))
            if value is not None:
                metrics["fluid_field_present_counts"][field] += 1
                if value is True:
                    metrics["fluid_true_counts"][field] += 1

    for metrics in runs.values():
        first_ms = metrics["first_observation_ms"]
        last_ms = metrics["last_observation_ms"]
        if first_ms is not None and last_ms is not None and last_ms >= first_ms:
            metrics["duration_seconds"] = (last_ms - first_ms) / 1000.0
        first_pos = metrics["first_position"]
        last_pos = metrics["last_position"]
        if first_pos is not None and last_pos is not None:
            metrics["net_horizontal_displacement"] = math.hypot(
                last_pos[0] - first_pos[0], last_pos[2] - first_pos[2]
            )


def _load_events(archive: zipfile.ZipFile, runs: dict[str, dict[str, Any]]) -> None:
    for row in _jsonl_rows(archive, "events.jsonl"):
        metrics = _ensure_run(runs, row.get("run_id"))
        metrics["event_count"] += 1
        payload = _object(row.get("payload"))
        event_type = payload.get("event_type")
        event_name = event_type.strip() if isinstance(event_type, str) and event_type.strip() else "unknown"
        metrics["event_type_counts"][event_name] += 1
        if event_name == "neural_action_attempted":
            metrics["policy_attempt_event_count"] += 1
        elif event_name == "neural_action_outcome":
            metrics["policy_outcome_event_count"] += 1
            if payload.get("success") is True:
                metrics["policy_outcome_success_count"] += 1
            elif payload.get("success") is False:
                metrics["policy_outcome_failure_count"] += 1


def _load_transitions(archive: zipfile.ZipFile, runs: dict[str, dict[str, Any]]) -> None:
    for row in _jsonl_rows(archive, "transitions.jsonl"):
        metrics = _ensure_run(runs, row.get("run_id"))
        metrics["transition_count"] += 1
        reward = _finite(row.get("reward"))
        if reward is not None:
            metrics["transition_reward_sum"] += reward
            metrics["transition_reward_count"] += 1
        components = row.get("reward_components", {})
        if isinstance(components, dict):
            for name, value in components.items():
                number = _finite(value)
                if number is not None:
                    metrics["reward_component_sums"][str(name)] += number
    for metrics in runs.values():
        count = metrics["transition_reward_count"]
        if count:
            metrics["transition_reward_mean"] = metrics["transition_reward_sum"] / count


def _load_training_updates(
    archive: zipfile.ZipFile, runs: dict[str, dict[str, Any]]
) -> None:
    for row in _jsonl_rows(archive, "training_updates.jsonl"):
        metrics = _ensure_run(runs, row.get("run_id"))
        metrics["training_update_count"] += 1
        update_count = row.get("update_count")
        total_timesteps = row.get("total_timesteps")
        item = {
            "update_count": update_count if isinstance(update_count, int) and not isinstance(update_count, bool) else None,
            "total_timesteps": total_timesteps if isinstance(total_timesteps, int) and not isinstance(total_timesteps, bool) else None,
            "reward_mean": _finite(row.get("reward_mean")),
            "policy_loss": _finite(row.get("policy_loss")),
            "value_loss": _finite(row.get("value_loss")),
            "entropy": _finite(row.get("entropy")),
        }
        previous = metrics["training_update_latest"]
        if previous is None or (
            item["update_count"] is not None
            and (previous["update_count"] is None or item["update_count"] >= previous["update_count"])
        ):
            metrics["training_update_latest"] = item


def _clean_metrics(metrics: dict[str, Any]) -> dict[str, Any]:
    rows = metrics["decision_rows"]
    pair_count = max(0, len(rows) - 1)
    first_pos = metrics["first_position"]
    last_pos = metrics["last_position"]
    return {
        "run_id": metrics["run_id"],
        "initial_observation_sha256": metrics["initial_observation_sha256"],
        "observation_count": metrics["observation_count"],
        "decision_count": metrics["decision_count"],
        "event_count": metrics["event_count"],
        "transition_count": metrics["transition_count"],
        "training_update_count": metrics["training_update_count"],
        "duration_seconds": metrics["duration_seconds"],
        "action_counts": dict(sorted(metrics["action_counts"].items())),
        "event_type_counts": dict(sorted(metrics["event_type_counts"].items())),
        "decision_metrics": {
            "repeated_adjacent_action_pairs": metrics["repeated_adjacent_action_pairs"],
            "adjacent_action_pair_count": pair_count,
            "repeated_adjacent_action_rate": (
                metrics["repeated_adjacent_action_pairs"] / pair_count
                if pair_count else None
            ),
            "strategy_switch_count": metrics["strategy_switch_count"],
            "stationary_same_action_repeat_count": metrics["stationary_same_action_repeat_count"],
            "selected_action_parameter_repeat_count": metrics["selected_action_parameter_repeat_count"],
            "unique_selected_actions": len(metrics["action_counts"]),
            "selected_action_entropy_bits": metrics["selected_action_entropy_bits"],
            "stationary_distance_threshold_blocks": STATIONARY_DISTANCE_BLOCKS,
        },
        "position_metrics": {
            "observations_with_position": metrics["position_observation_count"],
            "position_observation_coverage": (
                metrics["position_observation_count"] / metrics["observation_count"]
                if metrics["observation_count"] else None
            ),
            "horizontal_path_length_blocks": metrics["horizontal_path_length"],
            "net_horizontal_displacement_blocks": (
                math.hypot(last_pos[0] - first_pos[0], last_pos[2] - first_pos[2])
                if first_pos is not None and last_pos is not None else None
            ),
        },
        "policy_execution_evidence": {
            "neural_action_attempted_events": metrics["policy_attempt_event_count"],
            "neural_action_outcome_events": metrics["policy_outcome_event_count"],
            "outcomes_marked_success": metrics["policy_outcome_success_count"],
            "outcomes_marked_failure": metrics["policy_outcome_failure_count"],
        },
        "transition_reward_summary": {
            "count": metrics["transition_reward_count"],
            "sum": metrics["transition_reward_sum"],
            "mean": metrics["transition_reward_mean"],
            "component_sums": dict(sorted(metrics["reward_component_sums"].items())),
        },
        "training_update_latest": metrics["training_update_latest"],
        "fluid_field_present_counts": dict(sorted(metrics["fluid_field_present_counts"].items())),
        "fluid_true_counts": dict(sorted(metrics["fluid_true_counts"].items())),
    }


def _write_decision_timeline(
    path: Path, runs: dict[str, dict[str, Any]]
) -> None:
    fields = [
        "run_id", "observation_sequence", "action_name", "action_parameters_json",
        "value_estimate", "duration_ticks", "selected_action_probability",
        "position_x", "position_y", "position_z",
    ]
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fields)
        writer.writeheader()
        for run_id in sorted(runs):
            metrics = runs[run_id]
            for decision in metrics["decision_rows"]:
                position = metrics["positions_by_sequence"].get(
                    decision["observation_sequence"]
                )
                writer.writerow({
                    "run_id": run_id,
                    "observation_sequence": decision["observation_sequence"],
                    "action_name": decision["action_name"],
                    "action_parameters_json": json.dumps(
                        decision["action_parameters"], sort_keys=True, separators=(",", ":")
                    ),
                    "value_estimate": decision["value_estimate"],
                    "duration_ticks": decision["duration_ticks"],
                    "selected_action_probability": decision["selected_action_probability"],
                    "position_x": position[0] if position is not None else None,
                    "position_y": position[1] if position is not None else None,
                    "position_z": position[2] if position is not None else None,
                })


def _load_annotations(path: Path, runs: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except OSError as error:
        raise ValueError(f"Could not read annotation file {path}: {error}") from error
    except json.JSONDecodeError as error:
        raise ValueError(f"Invalid annotation JSON in {path}: {error}") from error
    if not isinstance(raw, dict) or raw.get("schema_version") != ANNOTATION_SCHEMA_VERSION:
        raise ValueError(
            f"Annotation file must be an object with schema_version={ANNOTATION_SCHEMA_VERSION}."
        )
    trials = raw.get("trials")
    if not isinstance(trials, list):
        raise ValueError("Annotation file 'trials' must be a list.")
    result: dict[str, dict[str, Any]] = {}
    for index, item in enumerate(trials):
        if not isinstance(item, dict):
            raise ValueError(f"annotations.trials[{index}] must be an object.")
        run_id = item.get("run_id")
        if not isinstance(run_id, str) or not run_id.strip():
            raise ValueError(f"annotations.trials[{index}].run_id must be non-empty.")
        run_id = run_id.strip()
        if run_id in result:
            raise ValueError(f"Duplicate annotation for run {run_id!r}.")
        if run_id not in runs:
            raise ValueError(f"Annotation references run {run_id!r}, which is not in the ZIP.")
        scenario_id = item.get("scenario_id")
        if not isinstance(scenario_id, str) or not scenario_id.strip():
            raise ValueError(f"Annotation for {run_id!r} requires a non-empty scenario_id.")
        escaped = item.get("escaped")
        if not isinstance(escaped, bool):
            raise ValueError(f"Annotation for {run_id!r} requires escaped to be true or false.")
        escape_sequence = item.get("escape_observation_sequence")
        if escaped:
            escape_sequence = _positive_int(
                escape_sequence, f"annotation[{run_id}].escape_observation_sequence"
            )
            if escape_sequence not in runs[run_id]["observation_sequences"]:
                raise ValueError(
                    f"Escape sequence {escape_sequence} for run {run_id!r} "
                    "does not exist in observations.jsonl."
                )
        elif escape_sequence is not None:
            raise ValueError(
                f"Non-escaped run {run_id!r} must have a null escape_observation_sequence."
            )

        independent = item.get("independent_baseline", False)
        if not isinstance(independent, bool):
            raise ValueError(f"Annotation for {run_id!r}.independent_baseline must be boolean.")
        trial_id = item.get("trial_id", run_id)
        if not isinstance(trial_id, str) or not trial_id.strip():
            raise ValueError(f"Annotation for {run_id!r}.trial_id must be non-empty.")
        layout_id = item.get("layout_id")
        if layout_id is not None and not isinstance(layout_id, str):
            raise ValueError(f"Annotation for {run_id!r}.layout_id must be a string or null.")
        notes = item.get("notes", "")
        if not isinstance(notes, str) or len(notes) > 1000:
            raise ValueError(f"Annotation for {run_id!r}.notes must be a string up to 1000 chars.")

        def optional_hash(field: str) -> str | None:
            value = item.get(field)
            if value is None:
                return None
            if not isinstance(value, str) or len(value) != 64:
                raise ValueError(f"Annotation for {run_id!r}.{field} must be a 64-character SHA-256.")
            if any(character not in "0123456789abcdefABCDEF" for character in value):
                raise ValueError(f"Annotation for {run_id!r}.{field} is not hexadecimal.")
            return value.lower()

        result[run_id] = {
            "run_id": run_id,
            "trial_id": trial_id.strip(),
            "scenario_id": scenario_id.strip(),
            "layout_id": layout_id.strip() if isinstance(layout_id, str) and layout_id.strip() else None,
            "escaped": escaped,
            "escape_observation_sequence": escape_sequence,
            "decisions_to_escape": (
                sum(
                    1 for decision in runs[run_id]["decision_rows"]
                    if decision["observation_sequence"] < escape_sequence
                )
                if escaped else None
            ),
            "independent_baseline": independent,
            "checkpoint_sha256": optional_hash("checkpoint_sha256"),
            "memory_snapshot_sha256": optional_hash("memory_snapshot_sha256"),
            "world_seed": _jsonable(item.get("world_seed")),
            "notes": notes,
        }
    return result


def _summarize_annotations(
    annotations: dict[str, dict[str, Any]],
    runs: dict[str, dict[str, Any]],
) -> dict[str, Any] | None:
    if not annotations:
        return None
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in annotations.values():
        grouped[item["scenario_id"]].append(item)
    scenarios = {}
    for scenario_id, trials in sorted(grouped.items()):
        successes = sum(1 for trial in trials if trial["escaped"])
        independent = [trial for trial in trials if trial["independent_baseline"]]
        checkpoint_hashes = {t["checkpoint_sha256"] for t in independent}
        memory_hashes = {t["memory_snapshot_sha256"] for t in independent}
        initial_state_hashes = {
            # This fingerprints the first agent-visible observation payload.
            runs[trial["run_id"]]["initial_observation_sha256"]
            for trial in independent
        }
        layout_ids = {trial["layout_id"] for trial in independent}
        world_seeds = {json.dumps(trial["world_seed"], sort_keys=True) for trial in independent}
        strict_confirmed = (
            len(independent) == len(trials)
            and len(independent) >= 2
            and all(t["checkpoint_sha256"] for t in independent)
            and all(t["memory_snapshot_sha256"] for t in independent)
            and len(checkpoint_hashes) == 1
            and len(memory_hashes) == 1
            and len(layout_ids) == 1
            and None not in layout_ids
            and len(world_seeds) == 1
            and all(t["world_seed"] is not None for t in independent)
            and len(initial_state_hashes) == 1
            and None not in initial_state_hashes
        )
        scenarios[scenario_id] = {
            "annotated_trials": len(trials),
            "successful_trials": successes,
            "escape_success_rate": successes / len(trials),
            "median_decisions_to_escape": (
                statistics.median(
                    t["decisions_to_escape"] for t in trials if t["escaped"]
                )
                if any(t["escaped"] for t in trials) else None
            ),
            "independent_baseline_trials": len(independent),
            "strict_independent_baseline_confirmed": strict_confirmed,
            "checkpoint_hashes": sorted(h for h in checkpoint_hashes if h),
            "memory_snapshot_hashes": sorted(h for h in memory_hashes if h),
            "initial_observation_hashes": sorted(h for h in initial_state_hashes if h),
            "same_layout": len(layout_ids) == 1 and None not in layout_ids,
            "same_world_seed": len(world_seeds) == 1 and all(t["world_seed"] is not None for t in independent),
        }
    return {
        "annotated_trial_count": len(annotations),
        "scenario_count": len(scenarios),
        "scenarios": scenarios,
    }


def _annotation_template(run_ids: list[str]) -> dict[str, Any]:
    return {
        "schema_version": ANNOTATION_SCHEMA_VERSION,
        "instructions": (
            "Fill one trial entry per run after reviewing the Minecraft session. "
            "Annotations are evaluator-only and are never sent to MINEBRAIN."
        ),
        "trials": [
            {
                "run_id": run_id,
                "trial_id": run_id,
                "scenario_id": "PS-01",
                "layout_id": "hole-a",
                "escaped": False,
                "escape_observation_sequence": None,
                "independent_baseline": False,
                "checkpoint_sha256": None,
                "memory_snapshot_sha256": None,
                "world_seed": None,
                "notes": "",
            }
            for run_id in run_ids
        ],
    }


def _markdown_report(report: dict[str, Any]) -> str:
    lines = [
        "# MINEBRAIN problem-solving analysis",
        "",
        f"- Analyzer version: {report['analyzer_version']}",
        f"- Diagnostic ZIP SHA-256: `{report['diagnostic_zip_sha256']}`",
        f"- Source commit: `{report.get('source', {}).get('commit') or 'unknown'}`",
        f"- Model version in source metadata: `{report.get('source', {}).get('model_version') or 'unknown'}`",
        f"- Observation schema in source metadata: `{report.get('source', {}).get('observation_schema_version') or 'unknown'}`",
        "",
        "> This report analyzes stored behavior. It does not prove that the policy understood a problem, and the source checkpoint inventory does not prove which checkpoint was loaded for a specific run.",
        "",
        "## Run summaries",
        "",
        "| Run | Observations | Decisions | Top actions | Repeated adjacent actions | Strategy switches | Stationary same-action repeats | Duration |",
        "|---|---:|---:|---|---:|---:|---:|---:|",
    ]
    for run in report["runs"]:
        top_actions = ", ".join(
            f"{name} ({count})"
            for name, count in sorted(
                run["action_counts"].items(), key=lambda pair: (-pair[1], pair[0])
            )[:3]
        ) or "none"
        decision_metrics = run["decision_metrics"]
        rate = decision_metrics["repeated_adjacent_action_rate"]
        rate_text = f"{rate:.1%}" if rate is not None else "n/a"
        duration = run["duration_seconds"]
        duration_text = f"{duration:.1f}s" if duration is not None else "n/a"
        lines.append(
            f"| `{run['run_id']}` | {run['observation_count']} | {run['decision_count']} "
            f"| {top_actions} | {rate_text} | {decision_metrics['strategy_switch_count']} "
            f"| {decision_metrics['stationary_same_action_repeat_count']} | {duration_text} |"
        )
    lines.extend(["", "## Detailed findings", ""])
    for run in report["runs"]:
        dm = run["decision_metrics"]
        pm = run["position_metrics"]
        reward = run["transition_reward_summary"]
        lines.extend([
            f"### {run['run_id']}",
            "",
            f"- Selected actions: `{json.dumps(run['action_counts'], sort_keys=True)}`",
            f"- Event types: `{json.dumps(run['event_type_counts'], sort_keys=True)}`",
            f"- Policy attempts/outcomes: {run['policy_execution_evidence']['neural_action_attempted_events']} / {run['policy_execution_evidence']['neural_action_outcome_events']} "
            f"(success={run['policy_execution_evidence']['outcomes_marked_success']}, "
            f"failure={run['policy_execution_evidence']['outcomes_marked_failure']})",
            f"- Adjacent decisions repeating the same action: {dm['repeated_adjacent_action_pairs']} / {dm['adjacent_action_pair_count']} "
            f"({dm['repeated_adjacent_action_rate'] if dm['repeated_adjacent_action_rate'] is not None else 'n/a'})",
            f"- Strategy switches: {dm['strategy_switch_count']}",
            f"- Same-action repeats with movement <= {dm['stationary_distance_threshold_blocks']:.2f} blocks: {dm['stationary_same_action_repeat_count']}",
            f"- Unique selected actions: {dm['unique_selected_actions']}; action entropy: {dm['selected_action_entropy_bits']:.3f} bits",
            f"- Horizontal path length / net displacement: {pm['horizontal_path_length_blocks']:.3f} / "
            f"{pm['net_horizontal_displacement_blocks'] if pm['net_horizontal_displacement_blocks'] is not None else 'n/a'} blocks",
            f"- Transitions: {reward['count']}; reward sum / mean: {reward['sum']:.4f} / "
            f"{reward['mean'] if reward['mean'] is not None else 'n/a'}",
            f"- PPO training updates in run: {run['training_update_count']}",
            "",
        ])
    if report.get("evaluator_annotations"):
        annotations = report["evaluator_annotations"]
        lines.extend(["## Evaluator-only outcomes", ""])
        for scenario_id, scenario in annotations["scenarios"].items():
            lines.append(
                f"- **{scenario_id}:** {scenario['successful_trials']}/{scenario['annotated_trials']} "
                f"escaped ({scenario['escape_success_rate']:.1%}); median decisions to escape: "
                f"{scenario['median_decisions_to_escape']}; strict independent baseline confirmed: "
                f"{scenario['strict_independent_baseline_confirmed']}."
            )
        lines.extend([
            "",
            "These labels were supplied separately after the runs. They were not inserted into observations, action masks, rewards, or training data.",
            "",
        ])
    else:
        lines.extend([
            "## Evaluator-only outcomes",
            "",
            "No evaluator annotations were supplied. Escape success rate and decisions-to-escape are therefore intentionally not reported.",
            "",
        ])
    lines.extend([
        "## Interpretation limits",
        "",
        "- Repeating an action while stationary is a behavioral indicator, not proof of random behavior or lack of understanding; the world may still have changed.",
        "- Strategy switches show action-name changes, not necessarily purposeful replanning.",
        "- Parameter indices such as `target_index` are local to each observation and are not treated as stable world-object identities.",
        "- Body action-attempt/outcome events are reported separately from policy decisions; a selected action is not assumed to have executed.",
        "- Reward changes and action frequencies alone do not prove durable learning or causal effects.",
        "- Evaluator annotations are separate, after-the-fact labels; they must never enter the policy input or reward during Track A.",
        "",
    ])
    return "\n".join(lines)


def analyze_diagnostics(
    diagnostics_zip: str | Path,
    output_dir: str | Path,
    *,
    annotations_path: str | Path | None = None,
) -> dict[str, Any]:
    """Analyze a diagnostic ZIP and write JSON, Markdown, and annotation template."""
    zip_path = Path(diagnostics_zip).expanduser()
    destination = Path(output_dir).expanduser()
    if not zip_path.is_file():
        raise FileNotFoundError(f"Diagnostic ZIP does not exist: {zip_path}")
    if not zipfile.is_zipfile(zip_path):
        raise ValueError(f"Input is not a valid ZIP archive: {zip_path}")
    destination.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zip_path, "r") as archive:
        names = set(archive.namelist())
        missing = REQUIRED_ARCHIVE_FILES - names
        if missing:
            raise ValueError(f"Diagnostic ZIP is missing required entries: {sorted(missing)}")
        manifest = _load_manifest(archive)
        runs: dict[str, dict[str, Any]] = {}
        decision_sequences = _load_decisions(archive, runs)
        _load_observations(archive, runs, decision_sequences)
        _finalize_decision_metrics(runs)
        _load_events(archive, runs)
        _load_transitions(archive, runs)
        _load_training_updates(archive, runs)

    for run_id, metrics in runs.items():
        missing_decisions = [
            seq for seq in decision_sequences.get(run_id, set())
            if seq not in metrics["observation_sequences"]
        ]
        if missing_decisions:
            raise ValueError(
                f"Run {run_id!r} has decisions linked to missing observations: "
                f"{missing_decisions[:5]}."
            )
    annotations = (
        _load_annotations(Path(annotations_path).expanduser(), runs)
        if annotations_path is not None else {}
    )
    run_reports = []
    for run_id in sorted(runs):
        clean = _clean_metrics(runs[run_id])
        if run_id in annotations:
            annotation = annotations[run_id]
            if annotation["escaped"]:
                escape_sequence = annotation["escape_observation_sequence"]
                # Escape time is not inferred from missing evaluator timestamps.
                clean["evaluator_outcome"] = {
                    "escaped": True,
                    "escape_observation_sequence": escape_sequence,
                    "decisions_to_escape": annotation["decisions_to_escape"],
                    "trial_id": annotation["trial_id"],
                    "scenario_id": annotation["scenario_id"],
                }
            else:
                clean["evaluator_outcome"] = {
                    "escaped": False,
                    "escape_observation_sequence": None,
                    "decisions_to_escape": None,
                    "trial_id": annotation["trial_id"],
                    "scenario_id": annotation["scenario_id"],
                }
        else:
            clean["evaluator_outcome"] = None
        run_reports.append(clean)

    report = {
        "analyzer_version": ANALYZER_VERSION,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "diagnostic_zip": str(zip_path.resolve()),
        "diagnostic_zip_sha256": _sha256_file(zip_path),
        "source": _object(manifest.get("source")),
        "manifest_counts": _object(manifest.get("counts")),
        "agent_id": manifest.get("agent_id"),
        "runs": run_reports,
        "evaluator_annotations": _summarize_annotations(annotations, runs),
        "annotation_schema_version": ANNOTATION_SCHEMA_VERSION,
        "notes": [
            "No evaluator labels are present unless a separate annotations file was supplied.",
            "No data from this analysis is sent to or injected into MINEBRAIN.",
        ],
    }
    destination.mkdir(parents=True, exist_ok=True)
    (destination / "problem-solving-report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    (destination / "problem-solving-report.md").write_text(
        _markdown_report(report), encoding="utf-8"
    )
    _write_decision_timeline(destination / "decision-timeline.csv", runs)
    template = _annotation_template(sorted(runs))
    (destination / "annotations.template.json").write_text(
        json.dumps(template, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Analyze a MINEBRAIN diagnostic ZIP without changing the archive or agent."
    )
    parser.add_argument("--diagnostics", type=Path, required=True, help="Input diagnostic ZIP.")
    parser.add_argument(
        "--output-dir", type=Path, default=Path("diagnostics/problem-solving"),
        help="Directory for Markdown/JSON reports and annotation template.",
    )
    parser.add_argument(
        "--annotations", type=Path, default=None,
        help="Optional evaluator-only JSON annotations file filled after the trial.",
    )
    args = parser.parse_args(argv)
    try:
        report = analyze_diagnostics(
            args.diagnostics, args.output_dir, annotations_path=args.annotations
        )
    except (OSError, ValueError, zipfile.BadZipFile) as error:
        print(f"Problem-solving analysis failed: {error}", file=sys.stderr)
        return 1
    print(f"Problem-solving report: {(args.output_dir / 'problem-solving-report.md').resolve()}")
    print(f"Machine-readable report: {(args.output_dir / 'problem-solving-report.json').resolve()}")
    print(f"Decision timeline: {(args.output_dir / 'decision-timeline.csv').resolve()}")
    print(f"Evaluator template: {(args.output_dir / 'annotations.template.json').resolve()}")
    print(f"Runs analyzed: {len(report['runs'])}")
    print("The analysis is read-only; evaluator annotations are not sent to MINEBRAIN.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())