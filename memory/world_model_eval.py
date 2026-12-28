"""Read-only, chronological evaluation for the empirical transition model.

This evaluates prediction quality, not policy skill. It trains on an earlier slice
of recorded transitions and performs prequential predictions on a later slice,
comparing action/context backoff against a global-average predictor.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sqlite3
from typing import Any
import zlib

from brain.world_model import TransitionOutcomeModel

MAX_PAYLOAD_BYTES = 8 * 1024 * 1024
OVERRIDE_EVENTS = {
    "safety_override",
    "control_override",
    "action_rejected",
    "movement_action_rejected",
}


def _decode_record(
    payload_json: str | None,
    payload_codec: str | None,
    payload_zlib: bytes | None,
) -> dict[str, Any]:
    if payload_codec in (None, "", "none"):
        raw = payload_json
    elif payload_codec == "zlib-json-v1":
        if not isinstance(payload_zlib, (bytes, bytearray, memoryview)):
            raise ValueError("compressed record has no payload bytes")
        decoder = zlib.decompressobj()
        decoded = decoder.decompress(bytes(payload_zlib), MAX_PAYLOAD_BYTES + 1)
        if len(decoded) > MAX_PAYLOAD_BYTES or decoder.unconsumed_tail:
            raise ValueError("decompressed payload exceeds the 8 MiB limit")
        decoded += decoder.flush()
        if len(decoded) > MAX_PAYLOAD_BYTES:
            raise ValueError("decompressed payload exceeds the 8 MiB limit")
        raw = decoded.decode("utf-8")
    else:
        raise ValueError(f"unsupported payload codec: {payload_codec!r}")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("record payload must be a JSON object")
    return value


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _components(value: Any) -> dict[str, Any]:
    if not isinstance(value, str):
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _payload_columns(connection: sqlite3.Connection, prefix: str) -> str:
    columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(records)")
    }
    compressed = (
        f"{prefix}.payload_zlib AS {prefix}_payload_zlib"
        if "payload_zlib" in columns else f"NULL AS {prefix}_payload_zlib"
    )
    codec = (
        f"{prefix}.payload_codec AS {prefix}_payload_codec"
        if "payload_codec" in columns else f"NULL AS {prefix}_payload_codec"
    )
    return (
        f"{prefix}.payload_json AS {prefix}_payload_json, "
        f"{compressed}, {codec}"
    )


def _load_action_execution_evidence(
    connection: sqlite3.Connection, agent_id: str
) -> tuple[dict[tuple[str, int, str], bool], set[tuple[str, int]]]:
    """Read attempted-action evidence separately from task-success outcomes."""
    payload_columns = _payload_columns(connection, "record")
    events = connection.execute(
        f"""
        SELECT record.run_id, record.sequence AS event_record_sequence,
               {payload_columns}
        FROM records AS record
        WHERE record.agent_id = ? AND record.message_type = 'event'
        ORDER BY record.run_id, record.sequence, record.record_id
        """,
        (agent_id,),
    ).fetchall()
    execution: dict[tuple[str, int, str], bool] = {}
    excluded: set[tuple[str, int]] = set()
    for row in events:
        payload = _decode_record(
            row["record_payload_json"],
            row["record_payload_codec"],
            row["record_payload_zlib"],
        )
        event_type = payload.get("event_type")
        sequence = payload.get("observation_sequence")
        if (
            isinstance(sequence, bool)
            or not isinstance(sequence, int)
            or sequence <= 0
        ):
            continue
        run_id = str(row["run_id"])
        if event_type in OVERRIDE_EVENTS:
            # The body does not currently capture a state snapshot at the exact
            # interruption point. Even if the action was dispatched, the next
            # observation may include another controller's movement, so this
            # transition is censored rather than used as a predictive target.
            excluded.add((run_id, sequence))
            continue

        action_name = payload.get("action_name")
        executed: bool | None = None
        if event_type == "neural_action_attempted":
            if (
                payload.get("source") == "neural_policy"
                and payload.get("attempted") is True
            ):
                executed = True
        elif event_type == "neural_action_outcome":
            if payload.get("source") == "neural_policy":
                attempted = payload.get("attempted")
                if isinstance(attempted, bool):
                    executed = attempted
                elif payload.get("success") is True:
                    # Legacy positive events predate attempted/success separation.
                    executed = True
        elif event_type == "action_applied":
            policy_identity_matches = (
                payload.get("source") == "neural_policy"
                and isinstance(action_name, str)
                and payload.get("policy_action_name") == action_name
                and payload.get("safety_overridden") is False
            )
            if policy_identity_matches:
                attempted = payload.get("attempted")
                if isinstance(attempted, bool):
                    executed = attempted
                elif payload.get("success") is True or payload.get("success") is None:
                    # Legacy explicit policy action_applied telemetry can omit
                    # success; its action identity still confirms dispatch.
                    executed = True

        if isinstance(action_name, str) and action_name.strip() and executed is not None:
            key = (run_id, sequence, action_name)
            # Conflicting attempted/not-attempted telemetry is treated
            # conservatively: explicit non-attempt evidence wins. Task success
            # is not used as a proxy for whether the policy tried the action.
            if executed is False or key not in execution:
                execution[key] = executed

    return execution, excluded


def _load_excluded_sequences(
    connection: sqlite3.Connection, agent_id: str
) -> set[tuple[str, int]]:
    """Compatibility helper exposing overrides that occurred before dispatch."""
    return _load_action_execution_evidence(connection, agent_id)[1]


def _load_transition_samples(
    connection: sqlite3.Connection,
    agent_id: str,
) -> tuple[list[dict[str, Any]], int, int]:
    execution_evidence, excluded = _load_action_execution_evidence(connection, agent_id)
    previous_columns = _payload_columns(connection, "previous_record")
    next_columns = _payload_columns(connection, "next_record")
    query = f"""
        SELECT t.transition_id, t.run_id, t.observation_sequence,
               t.next_observation_sequence, t.action_name, t.reward,
               t.reward_components_json, t.done,
               {previous_columns},
               {next_columns}
        FROM transitions AS t
        JOIN records AS previous_record
          ON previous_record.agent_id = t.agent_id
         AND previous_record.run_id = t.run_id
         AND previous_record.sequence = t.observation_sequence
         AND previous_record.message_type = 'observation'
        LEFT JOIN records AS next_record
          ON next_record.agent_id = t.agent_id
         AND next_record.run_id = t.run_id
         AND next_record.sequence = t.next_observation_sequence
         AND next_record.message_type = 'observation'
        WHERE t.agent_id = ?
        ORDER BY t.transition_id
    """
    rows = connection.execute(query, (agent_id,)).fetchall()
    samples: list[dict[str, Any]] = []
    excluded_count = 0
    invalid_count = 0
    for row in rows:
        run_id = str(row["run_id"])
        sequence = int(row["observation_sequence"])
        action_name = row["action_name"]
        if (
            (run_id, sequence) in excluded
            or not isinstance(action_name, str)
            or not action_name.strip()
            or execution_evidence.get((run_id, sequence, action_name)) is not True
        ):
            # A transition without matching positive attempt telemetry was
            # never issued or remains unconfirmed. Failed task outcomes with a
            # confirmed attempt are intentionally retained as learning evidence.
            excluded_count += 1
            continue
        try:
            previous = _decode_record(
                row["previous_record_payload_json"],
                row["previous_record_payload_codec"],
                row["previous_record_payload_zlib"],
            )
            components = _components(row["reward_components_json"])
            death = _finite(components.get("death"))
            death_observed = death is not None and death < -0.001
            if row["next_observation_sequence"] is None:
                if not death_observed:
                    invalid_count += 1
                    continue
                # There is no next observation for a terminal death. Preserve the
                # explicit death target but do not invent health/hunger deltas.
                current = {}
            else:
                next_codec = row["next_record_payload_codec"]
                next_json = row["next_record_payload_json"]
                next_zlib = row["next_record_payload_zlib"]
                if next_codec in (None, "", "none") and next_json is None:
                    invalid_count += 1
                    continue
                if next_codec == "zlib-json-v1" and not isinstance(
                    next_zlib, (bytes, bytearray, memoryview)
                ):
                    invalid_count += 1
                    continue
                current = _decode_record(next_json, next_codec, next_zlib)
            reward = _finite(row["reward"])
            action_name = row["action_name"]
            if reward is None or not isinstance(action_name, str) or not action_name:
                invalid_count += 1
                continue
            samples.append({
                "transition_id": int(row["transition_id"]),
                "run_id": run_id,
                "previous": previous,
                "action_name": action_name,
                "current": current,
                "reward": reward,
                "death_observed": death_observed,
            })
        except (ValueError, TypeError, json.JSONDecodeError, UnicodeDecodeError, zlib.error):
            invalid_count += 1
    return samples, excluded_count, invalid_count


def _targets(sample: dict[str, Any]) -> dict[str, float | bool | None]:
    previous = sample["previous"]
    current = sample["current"]
    old_health = _finite(previous.get("health"))
    new_health = _finite(current.get("health"))
    old_hunger = _finite(previous.get("hunger"))
    new_hunger = _finite(current.get("hunger"))
    health_delta = (
        new_health - old_health
        if old_health is not None and new_health is not None else None
    )
    hunger_delta = (
        new_hunger - old_hunger
        if old_hunger is not None and new_hunger is not None else None
    )
    old_position = previous.get("position")
    new_position = current.get("position")
    movement = None
    if isinstance(old_position, dict) and isinstance(new_position, dict):
        old_x, old_z = _finite(old_position.get("x")), _finite(old_position.get("z"))
        new_x, new_z = _finite(new_position.get("x")), _finite(new_position.get("z"))
        if None not in (old_x, old_z, new_x, new_z):
            movement = math.hypot(new_x - old_x, new_z - old_z)
    return {
        "reward": sample["reward"],
        "health_delta": health_delta,
        "hunger_delta": hunger_delta,
        "movement_distance": movement,
        "death_observed": sample["death_observed"],
    }


class _Errors:
    def __init__(self) -> None:
        self.values: dict[str, list[float]] = {
            "reward": [], "health_delta": [], "hunger_delta": [],
            "movement_distance": [], "death_brier": [],
        }

    def add(self, prediction: dict[str, Any], target: dict[str, Any]) -> None:
        for name in ("reward", "health_delta", "hunger_delta", "movement_distance"):
            expected = prediction.get(f"expected_{name}")
            actual = target.get(name)
            if expected is not None and actual is not None:
                self.values[name].append(abs(float(expected) - float(actual)))
        death_probability = prediction.get("death_probability")
        if death_probability is not None:
            self.values["death_brier"].append(
                (float(death_probability) - float(bool(target["death_observed"]))) ** 2
            )

    def report(self) -> dict[str, Any]:
        return {
            name: {
                "sample_count": len(values),
                "mae_or_brier": (
                    round(sum(values) / len(values), 6) if values else None
                ),
            }
            for name, values in self.values.items()
        }


def evaluate_transition_model(
    connection: sqlite3.Connection,
    agent_id: str,
    *,
    train_fraction: float = 0.70,
) -> dict[str, Any]:
    """Chronologically compare contextual prediction with a global baseline."""
    if not isinstance(agent_id, str) or not agent_id.strip():
        raise ValueError("agent_id must be a non-empty string.")
    if (
        isinstance(train_fraction, bool)
        or not isinstance(train_fraction, (int, float))
        or not math.isfinite(float(train_fraction))
        or not 0.50 <= float(train_fraction) < 1.0
    ):
        raise ValueError("train_fraction must be between 0.50 and 1.0 (exclusive).")

    tables = {
        row["name"] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    if not {"records", "transitions"}.issubset(tables):
        raise RuntimeError("Database is missing records or transitions tables.")

    samples, excluded_count, invalid_count = _load_transition_samples(
        connection, agent_id
    )
    ordered_run_ids = list(dict.fromkeys(sample["run_id"] for sample in samples))
    if len(ordered_run_ids) >= 2:
        split_run_count = max(
            1,
            min(
                len(ordered_run_ids) - 1,
                int(len(ordered_run_ids) * float(train_fraction)),
            ),
        )
        training_run_ids = set(ordered_run_ids[:split_run_count])
        evaluation_run_ids = set(ordered_run_ids[split_run_count:])
        training = [
            sample for sample in samples if sample["run_id"] in training_run_ids
        ]
        evaluation = [
            sample for sample in samples if sample["run_id"] in evaluation_run_ids
        ]
        split_mode = "whole_run_holdout"
    elif len(samples) >= 2:
        # With one run available, use a chronological within-run split, but label
        # it clearly because it does not test cross-run generalization.
        split_count = max(
            1, min(len(samples) - 1, int(len(samples) * float(train_fraction)))
        )
        training = samples[:split_count]
        evaluation = samples[split_count:]
        training_run_ids = {samples[0]["run_id"]}
        evaluation_run_ids = {samples[0]["run_id"]}
        split_mode = "within_run_fallback"
    else:
        training = samples
        evaluation = []
        training_run_ids = set(ordered_run_ids)
        evaluation_run_ids = set()
        split_mode = "insufficient_runs"

    contextual = TransitionOutcomeModel()
    global_baseline = TransitionOutcomeModel(
        minimum_context_samples=100000,
        minimum_action_samples=100000,
        minimum_global_samples=12,
    )
    for sample in training:
        contextual.observe_transition(
            sample["previous"], sample["action_name"], sample["current"],
            reward=sample["reward"], death_observed=sample["death_observed"],
            policy_action_executed=True,
        )
        global_baseline.observe_transition(
            sample["previous"], sample["action_name"], sample["current"],
            reward=sample["reward"], death_observed=sample["death_observed"],
            policy_action_executed=True,
        )

    contextual_errors = _Errors()
    baseline_errors = _Errors()
    contextual_predictions = 0
    baseline_predictions = 0
    for sample in evaluation:
        target = _targets(sample)
        contextual_prediction = contextual.predict(
            sample["previous"], sample["action_name"]
        )
        baseline_prediction = global_baseline.predict(
            sample["previous"], sample["action_name"]
        )
        if contextual_prediction is not None:
            contextual_predictions += 1
            contextual_errors.add(contextual_prediction, target)
        if baseline_prediction is not None:
            baseline_predictions += 1
            baseline_errors.add(baseline_prediction, target)

        # Prequential evaluation: score each held-out transition before using it
        # to update either model for the next held-out prediction.
        contextual.observe_transition(
            sample["previous"], sample["action_name"], sample["current"],
            reward=sample["reward"], death_observed=sample["death_observed"],
            policy_action_executed=True,
        )
        global_baseline.observe_transition(
            sample["previous"], sample["action_name"], sample["current"],
            reward=sample["reward"], death_observed=sample["death_observed"],
            policy_action_executed=True,
        )

    return {
        "report_version": 1,
        "agent_id": agent_id,
        "evaluation_method": (
            f"chronological_{round(float(train_fraction) * 100)}_percent_"
            f"{split_mode}_prequential"
        ),
        "split_mode": split_mode,
        "available_runs": len(ordered_run_ids),
        "training_runs": len(training_run_ids),
        "evaluation_runs": len(evaluation_run_ids),
        "transitions_seen": len(samples) + excluded_count + invalid_count,
        "usable_transitions": len(samples),
        "excluded_unexecuted_or_overridden": excluded_count,
        "invalid_or_unpaired_transitions": invalid_count,
        "training_transitions": len(training),
        "evaluation_transitions": len(evaluation),
        "contextual_predictions": contextual_predictions,
        "global_baseline_predictions": baseline_predictions,
        "contextual_metrics": contextual_errors.report(),
        "global_baseline_metrics": baseline_errors.report(),
        "contextual_model_state": contextual.state_dict(),
        "limitations": [
            "Predictive accuracy does not measure policy skill or survival improvement.",
            "Action-conditioned observations are not causal treatment effects.",
            "Only recorded override events are excluded; unrecorded control delegation may remain.",
            "Evaluation is prequential and adapts after each held-out prediction within the held-out run.",
            "A whole-run split tests cross-run generalization; the one-run fallback does not.",
            "No PPO checkpoint or SQLite row is changed by this evaluator.",
        ],
    }


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Read-only chronological evaluation of the MINEBRAIN world-model baseline."
    )
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--agent-id", required=True)
    parser.add_argument("--output", type=Path, default=Path("world_model_evaluation.json"))
    args = parser.parse_args(argv)
    if not args.db.is_file():
        parser.error(f"Database does not exist: {args.db}")
    connection = sqlite3.connect(
        args.db.resolve().as_uri() + "?mode=ro", uri=True, timeout=10.0
    )
    connection.row_factory = sqlite3.Row
    try:
        report = evaluate_transition_model(connection, args.agent_id)
    finally:
        connection.close()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True, allow_nan=False),
        encoding="utf-8",
    )
    print(f"Read-only evaluation complete: {args.output}")
    print(
        f"Usable={report['usable_transitions']} "
        f"train={report['training_transitions']} "
        f"eval={report['evaluation_transitions']} "
        f"excluded={report['excluded_unexecuted_or_overridden']}"
    )
    print("Contextual metrics:")
    print(json.dumps(report["contextual_metrics"], indent=2))
    print("Global baseline metrics:")
    print(json.dumps(report["global_baseline_metrics"], indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
