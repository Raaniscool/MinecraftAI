"""Summarize per-run exploration metrics from MINEBRAIN's SQLite memory."""
from __future__ import annotations

import argparse
import json
import math
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .store import DEFAULT_DB_PATH, open_database


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def _position(payload: dict[str, Any]) -> tuple[float, float] | None:
    raw = payload.get("position")
    if not isinstance(raw, dict):
        return None
    x = _finite_number(raw.get("x"))
    z = _finite_number(raw.get("z"))
    if x is None or z is None:
        return None
    return x, z


def _duration_seconds(started_at: str, ended_at: str | None) -> float | None:
    try:
        start = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
        if ended_at:
            end = datetime.fromisoformat(ended_at.replace("Z", "+00:00"))
        else:
            end = datetime.now(timezone.utc)
        if start.tzinfo is None:
            start = start.replace(tzinfo=timezone.utc)
        if end.tzinfo is None:
            end = end.replace(tzinfo=timezone.utc)
        return max(0.0, (end - start).total_seconds())
    except (TypeError, ValueError):
        return None


def summarize_run(
    connection: sqlite3.Connection, run: sqlite3.Row
) -> dict[str, Any]:
    """Compute position, reward, health, and action metrics for one run."""
    records = connection.execute(
        """
        SELECT sequence, message_type, payload_json
        FROM records
        WHERE agent_id = ? AND run_id = ?
        ORDER BY sequence
        """,
        (run["agent_id"], run["run_id"]),
    ).fetchall()

    observations: list[dict[str, Any]] = []
    death_count = 0
    event_counts: dict[str, int] = {}
    neural_action_outcomes: dict[str, dict[str, int]] = {}
    for record in records:
        payload = json.loads(record["payload_json"])
        if record["message_type"] == "observation":
            observations.append(payload)
            continue

        event_name = payload.get("event_type")
        if isinstance(event_name, str):
            event_counts[event_name] = event_counts.get(event_name, 0) + 1
        if event_name == "death":
            death_count += 1
        if (
            event_name == "neural_action_outcome"
            and payload.get("source") == "neural_policy"
            and isinstance(payload.get("action_name"), str)
        ):
            action_name = payload["action_name"]
            counts = neural_action_outcomes.setdefault(
                action_name, {"attempts": 0, "successes": 0, "failures": 0}
            )
            counts["attempts"] += 1
            if payload.get("success") is True:
                counts["successes"] += 1
            else:
                counts["failures"] += 1

    valid_positions = [
        position for payload in observations
        if (position := _position(payload)) is not None
    ]
    cells = {
        (math.floor(x / 4.0), math.floor(z / 4.0))
        for x, z in valid_positions
    }

    path_distance = 0.0
    for previous, current in zip(valid_positions, valid_positions[1:]):
        path_distance += math.hypot(
            current[0] - previous[0], current[1] - previous[1]
        )

    net_displacement = 0.0
    if len(valid_positions) >= 2:
        net_displacement = math.hypot(
            valid_positions[-1][0] - valid_positions[0][0],
            valid_positions[-1][1] - valid_positions[0][1],
        )

    health_values = [
        value for payload in observations
        if (value := _finite_number(payload.get("health"))) is not None
    ]
    hunger_values = [
        value for payload in observations
        if (value := _finite_number(payload.get("hunger"))) is not None
    ]

    def total_drops(values: list[float]) -> float:
        return sum(
            max(0.0, previous - current)
            for previous, current in zip(values, values[1:])
        )

    transition = connection.execute(
        """
        SELECT COUNT(*) AS count, COALESCE(SUM(reward), 0.0) AS reward_sum,
               COALESCE(AVG(reward), 0.0) AS reward_mean
        FROM transitions
        WHERE agent_id = ? AND run_id = ?
        """,
        (run["agent_id"], run["run_id"]),
    ).fetchone()

    actions = connection.execute(
        """
        SELECT action_name, COUNT(*) AS count
        FROM decisions
        WHERE agent_id = ? AND run_id = ?
        GROUP BY action_name
        ORDER BY count DESC, action_name
        """,
        (run["agent_id"], run["run_id"]),
    ).fetchall()

    first_position = valid_positions[0] if valid_positions else None
    last_position = valid_positions[-1] if valid_positions else None

    return {
        "run_id": run["run_id"],
        "status": run["status"],
        "duration_seconds": _duration_seconds(run["started_at"], run["ended_at"]),
        "observation_count": len(observations),
        "transition_count": int(transition["count"]),
        "unique_4x4_cells": len(cells),
        "path_distance_xz": path_distance,
        "net_displacement_xz": net_displacement,
        "first_position": first_position,
        "last_position": last_position,
        "health_points_lost": total_drops(health_values),
        "minimum_health": min(health_values) if health_values else None,
        "hunger_points_lost": total_drops(hunger_values),
        "minimum_hunger": min(hunger_values) if hunger_values else None,
        "deaths": death_count,
        "reward_sum": float(transition["reward_sum"]),
        "reward_mean": float(transition["reward_mean"]),
        "actions": [(row["action_name"], int(row["count"])) for row in actions],
        "event_counts": event_counts,
        "neural_action_outcomes": neural_action_outcomes,
    }


def _format_number(value: float | None, digits: int = 2) -> str:
    return "n/a" if value is None else f"{value:.{digits}f}"


def print_summary(summary: dict[str, Any]) -> None:
    print(f"Run: {summary['run_id']} ({summary['status']})")
    print(f"  Duration: {_format_number(summary['duration_seconds'], 1)} seconds")
    print(
        f"  Observations / transitions: {summary['observation_count']} / "
        f"{summary['transition_count']}"
    )
    print(f"  Unique 4x4 X/Z cells: {summary['unique_4x4_cells']}")
    print(f"  Path distance (horizontal blocks): {_format_number(summary['path_distance_xz'])}")
    print(f"  Net displacement (horizontal blocks): {_format_number(summary['net_displacement_xz'])}")
    print(
        f"  Health lost / minimum health: "
        f"{_format_number(summary['health_points_lost'])} / "
        f"{_format_number(summary['minimum_health'])}"
    )
    print(
        f"  Hunger lost / minimum hunger: "
        f"{_format_number(summary['hunger_points_lost'])} / "
        f"{_format_number(summary['minimum_hunger'])}"
    )
    print(f"  Deaths: {summary['deaths']}")
    print(
        f"  Reward sum / mean: {_format_number(summary['reward_sum'], 4)} / "
        f"{_format_number(summary['reward_mean'], 4)}"
    )
    actions = ", ".join(f"{name}={count}" for name, count in summary["actions"])
    print(f"  Actions: {actions or 'none'}")
    outcomes = summary.get("neural_action_outcomes", {})
    if outcomes:
        formatted = ", ".join(
            f"{name}={counts['successes']}/{counts['attempts']}"
            for name, counts in sorted(outcomes.items())
        )
        print(f"  Neural action successes: {formatted}")
    notable = {
        name: count
        for name, count in summary.get("event_counts", {}).items()
        if name in {
            "block_break_verified",
            "block_placement_completed",
            "item_pickup_verified",
            "crafting_cycle_finished",
            "eating_completed",
            "curiosity_experiment_result",
            "user_command_completed",
            "survival_eating_completed",
        }
    }
    if notable:
        print(f"  World outcomes: {notable}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Summarize MINEBRAIN exploration metrics for completed runs."
    )
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--run-id", action="append", dest="run_ids")
    parser.add_argument("--limit", type=int, default=5)
    args = parser.parse_args()

    if args.limit < 1:
        parser.error("--limit must be at least 1.")
    if not args.db.exists():
        parser.error(f"Memory database does not exist: {args.db}")

    connection = open_database(args.db)
    try:
        if args.run_ids:
            placeholders = ",".join("?" for _ in args.run_ids)
            runs = connection.execute(
                f"""
                SELECT agent_id, run_id, started_at, ended_at, status
                FROM runs
                WHERE run_id IN ({placeholders})
                ORDER BY started_at DESC
                """,
                tuple(args.run_ids),
            ).fetchall()
            found = {run["run_id"] for run in runs}
            missing = [run_id for run_id in args.run_ids if run_id not in found]
            if missing:
                parser.error("Unknown run ID(s): " + ", ".join(missing))
        else:
            runs = connection.execute(
                """
                SELECT agent_id, run_id, started_at, ended_at, status
                FROM runs
                ORDER BY started_at DESC
                LIMIT ?
                """,
                (args.limit,),
            ).fetchall()

        if not runs:
            print("No runs found.")
            return

        print("MINEBRAIN RUN EVALUATION")
        print(f"Database: {args.db.resolve()}")
        print()
        for index, run in enumerate(runs):
            if index:
                print()
            print_summary(summarize_run(connection, run))
    finally:
        connection.close()


if __name__ == "__main__":
    main()
