"""Read-only command-line summary of MINEBRAIN's saved memory."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from .store import DEFAULT_DB_PATH, open_database


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Inspect MINEBRAIN's saved observations and events."
    )
    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB_PATH,
        help="Database path (default: data/minebrain_memory.sqlite3)",
    )
    parser.add_argument("--limit", type=int, default=8)
    args = parser.parse_args()

    if args.limit < 1:
        parser.error("--limit must be at least 1.")

    if not args.db.exists():
        print("No memory database exists yet: " + str(args.db))
        return

    connection = open_database(args.db)
    try:
        print("MINEBRAIN MEMORY")
        print("Database: " + str(args.db.resolve()))
        print()

        agents = connection.execute(
            "SELECT agent_id, created_at FROM agents ORDER BY created_at"
        ).fetchall()
        print("Agents: " + str(len(agents)))
        for agent in agents:
            print("  - " + agent["agent_id"])

        runs = connection.execute(
            """
            SELECT agent_id, run_id, started_at, ended_at, status
            FROM runs
            ORDER BY started_at DESC
            """
        ).fetchall()
        print("Runs: " + str(len(runs)))
        for run in runs:
            print(
                "  - "
                + run["run_id"]
                + " | "
                + run["status"]
                + " | started "
                + run["started_at"]
            )

        counts = connection.execute(
            """
            SELECT message_type, COUNT(*) AS total
            FROM records
            GROUP BY message_type
            ORDER BY message_type
            """
        ).fetchall()
        print()
        print("Saved records:")
        if not counts:
            print("  No records yet.")
        else:
            for count in counts:
                print("  " + count["message_type"] + ": " + str(count["total"]))

        decision_counts = connection.execute(
            """
            SELECT action_name, COUNT(*) AS total
            FROM decisions
            GROUP BY action_name
            ORDER BY total DESC, action_name
            """
        ).fetchall()
        decision_total = sum(row["total"] for row in decision_counts)
        print("Neural decisions: " + str(decision_total))
        for row in decision_counts:
            print("  " + row["action_name"] + ": " + str(row["total"]))

        transition_summary = connection.execute(
            """
            SELECT COUNT(*) AS total, COALESCE(SUM(reward), 0.0) AS reward_sum,
                   COALESCE(AVG(reward), 0.0) AS reward_mean,
                   COALESCE(SUM(done), 0) AS terminal_count
            FROM transitions
            """
        ).fetchone()
        print()
        print("Experience transitions: " + str(transition_summary["total"]))
        print("  Total recorded reward: " + str(round(transition_summary["reward_sum"], 4)))
        print("  Mean reward per transition: " + str(round(transition_summary["reward_mean"], 4)))
        print("  Terminal transitions: " + str(transition_summary["terminal_count"]))

        training_updates = connection.execute(
            """
            SELECT update_count, total_timesteps, batch_size, reward_mean,
                   reward_sum, policy_loss, value_loss, entropy, created_at
            FROM training_updates
            ORDER BY training_update_id DESC
            LIMIT ?
            """,
            (args.limit,),
        ).fetchall()
        total_updates = connection.execute(
            "SELECT COUNT(*) AS total FROM training_updates"
        ).fetchone()["total"]
        print()
        print("PPO training updates: " + str(total_updates))
        if not training_updates:
            print("  No PPO updates yet.")
        for update in training_updates:
            print(
                "  update "
                + str(update["update_count"])
                + " | steps "
                + str(update["total_timesteps"])
                + " | batch "
                + str(update["batch_size"])
                + " | mean reward "
                + str(round(update["reward_mean"], 4))
                + " | policy loss "
                + str(round(update["policy_loss"], 4))
                + " | value loss "
                + str(round(update["value_loss"], 4))
            )

        latest_decisions = connection.execute(
            """
            SELECT observation_sequence, action_name, duration_ticks,
                   value_estimate, created_at
            FROM decisions
            ORDER BY decision_id DESC
            LIMIT ?
            """,
            (args.limit,),
        ).fetchall()
        print()
        print("Latest neural decisions (newest first):")
        if not latest_decisions:
            print("  No decisions yet.")
        for decision in latest_decisions:
            print(
                "  observation "
                + str(decision["observation_sequence"])
                + " -> "
                + decision["action_name"]
                + " ( "
                + str(decision["duration_ticks"])
                + " ticks; value estimate "
                + str(round(decision["value_estimate"], 4))
                + " )"
            )

        latest = connection.execute(
            """
            SELECT record_id, message_type, sequence, sent_at_ms, payload_json
            FROM records
            ORDER BY record_id DESC
            LIMIT ?
            """,
            (args.limit,),
        ).fetchall()

        print()
        print("Latest records (newest first):")
        for record in latest:
            payload = json.loads(record["payload_json"])
            if record["message_type"] == "observation":
                position = payload.get("position", {})
                details = (
                    "position="
                    + str(position)
                    + ", health="
                    + str(payload.get("health"))
                    + ", hunger="
                    + str(payload.get("hunger"))
                    + ", nearby_entities="
                    + str(len(payload.get("nearby_entities", [])))
                )
            else:
                details = "event=" + str(payload.get("event_type", "unknown"))

            print(
                "  #"
                + str(record["record_id"])
                + " "
                + record["message_type"]
                + " seq="
                + str(record["sequence"])
                + " | "
                + details
            )
    finally:
        connection.close()


if __name__ == "__main__":
    main()
