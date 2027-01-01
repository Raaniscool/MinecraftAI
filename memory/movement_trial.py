"""Export one MINEBRAIN run's movement and threat evidence without modifying its DB."""
from __future__ import annotations

import argparse
import csv
import json
import math
import sqlite3
from collections import Counter
from pathlib import Path
from typing import Any

from brain.actions import ACTION_NAMES
from memory.store import DEFAULT_DB_PATH


def open_readonly_database(path: str | Path) -> sqlite3.Connection:
    """Open an existing SQLite database in read-only/query-only mode."""
    database_path = Path(path)
    if not database_path.is_file():
        raise FileNotFoundError(f"Memory database does not exist: {database_path}")
    connection = sqlite3.connect(database_path.resolve().as_uri() + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    return connection


def _object(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _json(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True, allow_nan=False)


def _decode_json(value: Any, fallback: Any) -> Any:
    if not isinstance(value, str):
        return fallback
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return fallback


def _nearest_entity(observation: dict[str, Any]) -> dict[str, Any]:
    nearby = observation.get("nearby_entities")
    if not isinstance(nearby, list):
        return {}
    candidates = [
        entity for entity in nearby
        if isinstance(entity, dict) and _finite(entity.get("distance")) is not None
    ]
    return min(candidates, key=lambda entity: float(entity["distance"])) if candidates else {}


def _probability_map(raw: Any) -> tuple[list[float] | None, bool]:
    values = _decode_json(raw, None)
    if not isinstance(values, list) or len(values) != len(ACTION_NAMES):
        return None, False
    normalized: list[float] = []
    for value in values:
        number = _finite(value)
        if number is None or number < 0.0:
            return None, False
        normalized.append(number)
    if not math.isclose(sum(normalized), 1.0, abs_tol=1e-4):
        return None, False
    return normalized, True


OBSERVATION_COLUMNS = [
    "run_id", "agent_id", "sequence", "sent_at_ms", "observation_timestamp",
    "observation_payload_json",
    "x", "y", "z", "delta_x", "delta_z", "horizontal_displacement",
    "horizontal_speed_blocks_per_second", "yaw", "pitch",
    "velocity_x", "velocity_y", "velocity_z", "health", "hunger", "on_ground",
    "nearby_entity_count", "nearby_entity_total_count",
    "nearest_entity_id", "nearest_entity_name", "nearest_entity_type",
    "nearest_entity_type_id", "nearest_entity_distance",
    "nearest_entity_dx", "nearest_entity_dy", "nearest_entity_dz",
    "nearest_entity_bearing_degrees", "direction_reference",
    "direction_reference_bearing_degrees", "p_direct_horizontal_movement",
    "p_direct_horizontal_away_from_direction_reference",
    "p_direct_horizontal_toward_direction_reference",
    "p_direct_horizontal_lateral_to_direction_reference",
    "nearby_entities_json", "recent_damage_sources_json", "status_effects_json",
    "environment_json", "curiosity_json",
    "navigation_paths_json", "movement_controller_json",
    "pathfinder_active", "selected_action", "duration_ticks", "value_estimate",
    "action_parameters_json", "probabilities_valid", "probabilities_json",
    "policy_context_json",
] + [f"p_{name}" for name in ACTION_NAMES]

EVENT_COLUMNS = [
    "run_id", "agent_id", "sequence", "sent_at_ms", "event_timestamp",
    "event_type", "observation_sequence", "action_name", "controller", "details_json",
]

TRANSITION_COLUMNS = [
    "run_id", "agent_id", "observation_sequence", "next_observation_sequence",
    "action_name", "action_parameters_json", "reward", "reward_components_json", "done",
]

# Relative movement vectors are kept in sync with src/body_agent.js ACTION_CONTROLS.
# Each tuple is (forward, right); diagonal vectors are normalized during analysis.
HORIZONTAL_ACTION_VECTORS = {
    "forward": (1.0, 0.0),
    "backward": (-1.0, 0.0),
    "strafe_left": (0.0, -1.0),
    "strafe_right": (0.0, 1.0),
    "forward_jump": (1.0, 0.0),
    "sneak_forward": (1.0, 0.0),
    "sprint_forward": (1.0, 0.0),
    "backward_jump": (-1.0, 0.0),
    "sneak_backward": (-1.0, 0.0),
    "sneak_left": (0.0, -1.0),
    "sneak_right": (0.0, 1.0),
    "sprint_left": (1.0, -1.0),
    "sprint_right": (1.0, 1.0),
    "sprint_jump": (1.0, 0.0),
}


def _directional_probability_mass(
    probabilities: list[float] | None,
    yaw: float | None,
    entity_dx: float | None,
    entity_dz: float | None,
) -> tuple[float | None, float | None, float | None, float | None]:
    """Estimate policy probability mass for direct movement relative to an entity."""
    if probabilities is None:
        return None, None, None, None
    horizontal_total = sum(
        probabilities[ACTION_NAMES.index(name)]
        for name in HORIZONTAL_ACTION_VECTORS
    )
    if yaw is None or entity_dx is None or entity_dz is None:
        return horizontal_total, None, None, None
    entity_length = math.hypot(entity_dx, entity_dz)
    if entity_length <= 1e-9:
        return horizontal_total, None, None, None

    forward_x, forward_z = -math.sin(yaw), -math.cos(yaw)
    right_x, right_z = math.cos(yaw), -math.sin(yaw)
    away = toward = lateral = 0.0
    for name, (forward, right) in HORIZONTAL_ACTION_VECTORS.items():
        action_x = forward * forward_x + right * right_x
        action_z = forward * forward_z + right * right_z
        action_length = math.hypot(action_x, action_z)
        if action_length <= 1e-9:
            continue
        alignment = (
            action_x * entity_dx + action_z * entity_dz
        ) / (action_length * entity_length)
        probability = probabilities[ACTION_NAMES.index(name)]
        if alignment < -1e-6:
            away += probability
        elif alignment > 1e-6:
            toward += probability
        else:
            lateral += probability
    return horizontal_total, away, toward, lateral


def export_run(
    connection: sqlite3.Connection,
    run_id: str,
    output_dir: str | Path,
    *,
    agent_id: str | None = None,
    reference_target: tuple[float, float] | None = None,
) -> dict[str, Any]:
    """Export observations, decisions, and events for exactly one recorded run."""
    connection.row_factory = sqlite3.Row
    if reference_target is not None:
        if (
            not isinstance(reference_target, (tuple, list))
            or len(reference_target) != 2
            or _finite(reference_target[0]) is None
            or _finite(reference_target[1]) is None
        ):
            raise ValueError("reference_target must contain finite world X and Z coordinates.")
        reference_target = (float(reference_target[0]), float(reference_target[1]))
    if not isinstance(run_id, str) or not run_id.strip():
        raise ValueError("run_id must be a non-empty string.")

    available_agents = [
        row["agent_id"]
        for row in connection.execute(
            "SELECT DISTINCT agent_id FROM records WHERE run_id = ? ORDER BY agent_id",
            (run_id,),
        ).fetchall()
    ]
    if not available_agents:
        raise ValueError(f"No recorded messages found for run {run_id!r}.")
    if agent_id is None:
        if len(available_agents) != 1:
            raise ValueError(
                f"Run ID {run_id!r} belongs to multiple agents; specify --agent-id."
            )
        agent_id = available_agents[0]
    elif agent_id not in available_agents:
        raise ValueError(f"Agent {agent_id!r} has no records for run {run_id!r}.")

    records = connection.execute(
        """
        SELECT sequence, message_type, sent_at_ms, payload_json
        FROM records
        WHERE agent_id = ? AND run_id = ?
        ORDER BY sequence
        """,
        (agent_id, run_id),
    ).fetchall()
    decision_columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(decisions)")
    }
    policy_context_select = (
        "policy_context_json"
        if "policy_context_json" in decision_columns
        else "'{}' AS policy_context_json"
    )
    decision_parameters_select = (
        "action_parameters_json"
        if "action_parameters_json" in decision_columns
        else "'{}' AS action_parameters_json"
    )
    decisions = connection.execute(
        f"""
        SELECT observation_sequence, action_name, {decision_parameters_select},
               duration_ticks, value_estimate, probabilities_json,
               {policy_context_select}
        FROM decisions
        WHERE agent_id = ? AND run_id = ?
        ORDER BY observation_sequence
        """,
        (agent_id, run_id),
    ).fetchall()
    transition_columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(transitions)")
    }
    transition_parameters_select = (
        "action_parameters_json"
        if "action_parameters_json" in transition_columns
        else "'{}' AS action_parameters_json"
    )
    transitions = connection.execute(
        f"""
        SELECT observation_sequence, next_observation_sequence, action_name,
               {transition_parameters_select}, reward, reward_components_json, done
        FROM transitions
        WHERE agent_id = ? AND run_id = ?
        ORDER BY observation_sequence
        """,
        (agent_id, run_id),
    ).fetchall()
    decisions_by_sequence = {
        int(row["observation_sequence"]): row for row in decisions
    }

    destination = Path(output_dir)
    destination.mkdir(parents=True, exist_ok=True)
    observation_path = destination / "observations.csv"
    event_path = destination / "events.csv"
    transition_path = destination / "transitions.csv"
    summary_path = destination / "summary.json"

    event_counts: Counter[str] = Counter()
    action_counts: Counter[str] = Counter()
    entity_type_counts: Counter[str] = Counter()
    reward_component_sums: Counter[str] = Counter()
    total_reward = 0.0
    observation_count = 0
    observations_with_entities = 0
    stall_count = 0
    damage_count = 0
    override_count = 0
    handoff_count = 0
    first_sent_at_ms: int | None = None
    last_sent_at_ms: int | None = None
    previous_position: tuple[float, float, int] | None = None

    with observation_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=OBSERVATION_COLUMNS)
        writer.writeheader()
        for record in records:
            if record["message_type"] != "observation":
                continue
            payload = _object(_decode_json(record["payload_json"], {}))
            position = _object(payload.get("position"))
            orientation = _object(payload.get("orientation"))
            velocity = _object(payload.get("velocity"))
            navigation = _object(payload.get("navigation"))
            nearest = _nearest_entity(payload)
            nearest_position = _object(nearest.get("position"))
            entity_list = payload.get("nearby_entities")
            if not isinstance(entity_list, list):
                entity_list = []
            entity_list = [entity for entity in entity_list if isinstance(entity, dict)]
            observation_count += 1
            if entity_list:
                observations_with_entities += 1
            for entity in entity_list:
                raw_type_id = entity.get("entity_type_id")
                if isinstance(raw_type_id, int) and not isinstance(raw_type_id, bool):
                    entity_type_counts[str(raw_type_id)] += 1

            sequence = int(record["sequence"])
            decision = decisions_by_sequence.get(sequence)
            probabilities, probabilities_valid = (
                _probability_map(decision["probabilities_json"])
                if decision is not None else (None, False)
            )
            action_name = decision["action_name"] if decision is not None else None
            if action_name:
                action_counts[action_name] += 1

            sent_at_ms = int(record["sent_at_ms"])
            first_sent_at_ms = sent_at_ms if first_sent_at_ms is None else min(first_sent_at_ms, sent_at_ms)
            last_sent_at_ms = sent_at_ms if last_sent_at_ms is None else max(last_sent_at_ms, sent_at_ms)

            current_x = _finite(position.get("x"))
            current_z = _finite(position.get("z"))
            delta_x = delta_z = horizontal_displacement = horizontal_speed = None
            if current_x is not None and current_z is not None:
                if previous_position is not None:
                    old_x, old_z, old_time = previous_position
                    elapsed_seconds = (sent_at_ms - old_time) / 1000.0
                    delta_x = current_x - old_x
                    delta_z = current_z - old_z
                    horizontal_displacement = math.hypot(delta_x, delta_z)
                    if elapsed_seconds > 0.0:
                        horizontal_speed = horizontal_displacement / elapsed_seconds
                previous_position = (current_x, current_z, sent_at_ms)

            entity_dx = (
                _finite(nearest_position.get("x")) - current_x
                if _finite(nearest_position.get("x")) is not None and current_x is not None else None
            )
            entity_dy = (
                _finite(nearest_position.get("y")) - _finite(position.get("y"))
                if _finite(nearest_position.get("y")) is not None
                and _finite(position.get("y")) is not None else None
            )
            entity_dz = (
                _finite(nearest_position.get("z")) - current_z
                if _finite(nearest_position.get("z")) is not None and current_z is not None else None
            )
            yaw = _finite(orientation.get("yaw"))
            relative_bearing = None
            if entity_dx is not None and entity_dz is not None and yaw is not None:
                forward_dot = entity_dx * -math.sin(yaw) + entity_dz * -math.cos(yaw)
                right_dot = entity_dx * math.cos(yaw) - entity_dz * math.sin(yaw)
                relative_bearing = math.degrees(math.atan2(right_dot, forward_dot))
            direction_dx, direction_dz = entity_dx, entity_dz
            direction_reference = (
                "nearest_entity"
                if direction_dx is not None and direction_dz is not None
                else "none"
            )
            if direction_reference == "none" and reference_target is not None:
                if current_x is not None and current_z is not None:
                    direction_dx = reference_target[0] - current_x
                    direction_dz = reference_target[1] - current_z
                    if math.hypot(direction_dx, direction_dz) > 1e-9:
                        direction_reference = "virtual_target"
            direction_bearing = None
            if direction_dx is not None and direction_dz is not None and yaw is not None:
                forward_dot = direction_dx * -math.sin(yaw) + direction_dz * -math.cos(yaw)
                right_dot = direction_dx * math.cos(yaw) - direction_dz * math.sin(yaw)
                direction_bearing = math.degrees(math.atan2(right_dot, forward_dot))
            horizontal_total, probability_away, probability_toward, probability_lateral = (
                _directional_probability_mass(probabilities, yaw, direction_dx, direction_dz)
            )

            row: dict[str, Any] = {
                "run_id": run_id,
                "agent_id": agent_id,
                "sequence": sequence,
                "sent_at_ms": sent_at_ms,
                "observation_timestamp": payload.get("timestamp"),
                "observation_payload_json": _json(payload),
                "x": current_x,
                "y": position.get("y"),
                "z": current_z,
                "delta_x": delta_x,
                "delta_z": delta_z,
                "horizontal_displacement": horizontal_displacement,
                "horizontal_speed_blocks_per_second": horizontal_speed,
                "yaw": yaw,
                "pitch": orientation.get("pitch"),
                "velocity_x": velocity.get("x"),
                "velocity_y": velocity.get("y"),
                "velocity_z": velocity.get("z"),
                "health": payload.get("health"),
                "hunger": payload.get("hunger"),
                "on_ground": payload.get("on_ground"),
                "nearby_entity_count": len(entity_list),
                "nearby_entity_total_count": navigation.get("entity_count"),
                "nearest_entity_id": nearest.get("entity_id"),
                "nearest_entity_name": nearest.get("name"),
                "nearest_entity_type": nearest.get("type"),
                "nearest_entity_type_id": nearest.get("entity_type_id"),
                "nearest_entity_distance": nearest.get("distance"),
                "nearest_entity_dx": entity_dx,
                "nearest_entity_dy": entity_dy,
                "nearest_entity_dz": entity_dz,
                "nearest_entity_bearing_degrees": relative_bearing,
                "direction_reference": direction_reference,
                "direction_reference_bearing_degrees": direction_bearing,
                "p_direct_horizontal_movement": horizontal_total,
                "p_direct_horizontal_away_from_direction_reference": probability_away,
                "p_direct_horizontal_toward_direction_reference": probability_toward,
                "p_direct_horizontal_lateral_to_direction_reference": probability_lateral,
                "nearby_entities_json": _json(entity_list),
                "recent_damage_sources_json": _json(payload.get("recent_damage_sources", [])),
                "status_effects_json": _json(payload.get("status_effects", [])),
                "environment_json": _json(payload.get("environment", {})),
                "curiosity_json": _json(payload.get("curiosity", {})),
                "navigation_paths_json": _json(navigation.get("paths", {})),
                "movement_controller_json": _json(navigation.get("movement_controller")),
                "pathfinder_active": navigation.get("pathfinder_active"),
                "selected_action": action_name,
                "duration_ticks": decision["duration_ticks"] if decision is not None else None,
                "value_estimate": decision["value_estimate"] if decision is not None else None,
                "action_parameters_json": decision["action_parameters_json"] if decision is not None else None,
                "probabilities_valid": probabilities_valid,
                "probabilities_json": decision["probabilities_json"] if decision is not None else None,
                "policy_context_json": decision["policy_context_json"] if decision is not None else None,
            }
            for index, name in enumerate(ACTION_NAMES):
                row[f"p_{name}"] = probabilities[index] if probabilities is not None else None
            writer.writerow(row)

    with event_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=EVENT_COLUMNS)
        writer.writeheader()
        for record in records:
            if record["message_type"] != "event":
                continue
            payload = _object(_decode_json(record["payload_json"], {}))
            event_type = str(payload.get("event_type", "unknown"))
            event_counts[event_type] += 1
            stall_count += event_type == "policy_movement_stalled"
            damage_count += event_type == "damage_taken"
            override_count += event_type in {"control_override", "safety_override", "action_rejected", "movement_action_rejected"}
            handoff_count += event_type == "movement_controller_handoff"
            writer.writerow({
                "run_id": run_id,
                "agent_id": agent_id,
                "sequence": record["sequence"],
                "sent_at_ms": record["sent_at_ms"],
                "event_timestamp": payload.get("timestamp"),
                "event_type": event_type,
                "observation_sequence": payload.get("observation_sequence"),
                "action_name": payload.get("action_name", payload.get("policy_action")),
                "controller": payload.get("controller"),
                "details_json": _json(payload),
            })

    with transition_path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=TRANSITION_COLUMNS)
        writer.writeheader()
        for transition in transitions:
            components = _object(_decode_json(transition["reward_components_json"], {}))
            reward = _finite(transition["reward"])
            if reward is not None:
                total_reward += reward
            for name, value in components.items():
                numeric = _finite(value)
                if numeric is not None:
                    reward_component_sums[str(name)] += numeric
            writer.writerow({
                "run_id": run_id,
                "agent_id": agent_id,
                "observation_sequence": transition["observation_sequence"],
                "next_observation_sequence": transition["next_observation_sequence"],
                "action_name": transition["action_name"],
                "action_parameters_json": transition["action_parameters_json"],
                "reward": transition["reward"],
                "reward_components_json": transition["reward_components_json"],
                "done": transition["done"],
            })

    summary = {
        "run_id": run_id,
        "agent_id": agent_id,
        "reference_target": list(reference_target) if reference_target is not None else None,
        "record_count": len(records),
        "observation_count": observation_count,
        "observations_with_nearby_entities": observations_with_entities,
        "decision_count": len(decisions),
        "transition_count": len(transitions),
        "total_transition_reward": round(total_reward, 6),
        "reward_component_sums": {
            name: round(value, 6)
            for name, value in sorted(reward_component_sums.items())
        },
        "action_counts": dict(sorted(action_counts.items())),
        "event_counts": dict(sorted(event_counts.items())),
        "entity_type_observation_counts": dict(sorted(entity_type_counts.items())),
        "policy_movement_stall_events": stall_count,
        "damage_taken_events": damage_count,
        "control_override_or_rejection_events": override_count,
        "movement_controller_handoff_events": handoff_count,
        "first_sent_at_ms": first_sent_at_ms,
        "last_sent_at_ms": last_sent_at_ms,
        "outputs": {
            "observations_csv": str(observation_path),
            "events_csv": str(event_path),
            "transitions_csv": str(transition_path),
            "summary_json": str(summary_path),
        },
        "notes": [
            "Entity type IDs are exported without a hostile/passive label.",
            "A nearby entity is not proof that it caused movement.",
            "Decision probabilities describe the policy distribution; the sampled action is recorded separately.",
            "Policy context stores the encoder's memory feature arrays when the database schema supports it.",
            "Directional probability columns use the direct horizontal action map from the body adapter; they are policy intent estimates, not measured movement.",
            "Directional probability mass estimates policy intent only; compare it with successive observed displacement and action outcome events.",
        ],
    }
    summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Export one MINEBRAIN run's movement, entity, policy, and override evidence."
    )
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--agent-id")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--reference-target-x", type=float)
    parser.add_argument("--reference-target-z", type=float)
    args = parser.parse_args()

    if not args.run_id.strip() or any(char in args.run_id for char in ("/", "\\", "\0")):
        parser.error("--run-id must be a non-empty ID without path separators.")
    if (args.reference_target_x is None) != (args.reference_target_z is None):
        parser.error("--reference-target-x and --reference-target-z must be supplied together.")
    reference_target = (
        (args.reference_target_x, args.reference_target_z)
        if args.reference_target_x is not None else None
    )
    output_dir = args.output_dir or Path("data") / "movement-analysis" / args.run_id

    connection = open_readonly_database(args.db)
    try:
        summary = export_run(
            connection,
            args.run_id,
            output_dir,
            agent_id=args.agent_id,
            reference_target=reference_target,
        )
    finally:
        connection.close()

    print(json.dumps(summary, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
