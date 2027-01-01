"""Tests for the per-run exploration evaluation report."""
from __future__ import annotations

import math
import tempfile
import unittest
from pathlib import Path

from memory.evaluate import summarize_run
from memory.store import open_database, record_decision, record_message, record_transition
from brain.actions import ACTION_NAMES


class EvaluationTests(unittest.TestCase):
    def test_run_summary_measures_cells_distance_and_resource_losses(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            connection = open_database(Path(directory) / "evaluation.sqlite3")
            try:
                base = {
                    "protocol_version": 1,
                    "agent_id": "evaluation-agent",
                    "run_id": "evaluation-run",
                }

                def send(message_type: str, sequence: int, payload: dict) -> None:
                    record_message(
                        connection,
                        {
                            **base,
                            "message_type": message_type,
                            "sequence": sequence,
                            "sent_at_ms": 1_798_000_000_000 + sequence * 1000,
                            "payload": payload,
                        },
                    )

                first = {
                    "position": {"x": 1.0, "y": 64.0, "z": -1.0},
                    "health": 20.0,
                    "hunger": 20,
                    "orientation": {"yaw": 0.0, "pitch": 0.0},
                    "velocity": {"x": 0.0, "y": 0.0, "z": 0.0},
                    "on_ground": True,
                    "environment": {"block_below": "grass_block"},
                    "nearby_entities": [],
                }
                second = {
                    **first,
                    "position": {"x": 5.0, "y": 64.0, "z": 3.0},
                    "health": 19.0,
                    "hunger": 18,
                }

                send("event", 1, {"event_type": "run_started"})
                send("observation", 2, first)
                send("observation", 3, second)
                send("event", 4, {
                    "event_type": "neural_action_outcome",
                    "source": "neural_policy",
                    "action_name": "craft_item",
                    "success": True,
                })
                send("event", 5, {
                    "event_type": "block_break_verified",
                    "block_name": "oak_log",
                })
                send("event", 6, {
                    "event_type": "block_placement_completed",
                    "item_name": "oak_planks",
                })
                send("event", 7, {"event_type": "run_ended"})

                decision = {
                    "action_name": "forward",
                    "duration_ticks": 8,
                    "value_estimate": 0.0,
                    "probabilities": [1.0 / len(ACTION_NAMES)] * len(ACTION_NAMES),
                }
                record_decision(
                    connection, "evaluation-agent", "evaluation-run", 2, decision
                )
                record_decision(
                    connection, "evaluation-agent", "evaluation-run", 3, decision
                )
                record_transition(
                    connection,
                    agent_id="evaluation-agent",
                    run_id="evaluation-run",
                    observation_sequence=2,
                    next_observation_sequence=3,
                    action_index=1,
                    action_name="forward",
                    action_parameters={},
                    old_log_probability=-2.0,
                    value_estimate=0.0,
                    reward=0.99,
                    reward_components={"discovery": 1.0, "step_cost": -0.01},
                    done=False,
                )

                run = connection.execute(
                    "SELECT agent_id, run_id, started_at, ended_at, status FROM runs"
                ).fetchone()
                summary = summarize_run(connection, run)

                self.assertEqual(summary["observation_count"], 2)
                self.assertEqual(summary["transition_count"], 1)
                self.assertEqual(summary["unique_4x4_cells"], 2)
                self.assertAlmostEqual(summary["path_distance_xz"], math.sqrt(32), places=5)
                self.assertAlmostEqual(summary["net_displacement_xz"], math.sqrt(32), places=5)
                self.assertAlmostEqual(summary["health_points_lost"], 1.0)
                self.assertAlmostEqual(summary["hunger_points_lost"], 2.0)
                self.assertAlmostEqual(summary["reward_sum"], 0.99)
                self.assertEqual(summary["actions"], [("forward", 2)])
                self.assertEqual(
                    summary["neural_action_outcomes"]["craft_item"],
                    {"attempts": 1, "successes": 1, "failures": 0},
                )
                self.assertEqual(summary["event_counts"]["block_break_verified"], 1)
                self.assertEqual(summary["event_counts"]["block_placement_completed"], 1)
            finally:
                connection.close()


if __name__ == "__main__":
    unittest.main()
