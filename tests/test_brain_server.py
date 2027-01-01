"""End-to-end test for observation, action, reward, and transition persistence."""
from __future__ import annotations

import json
import socket
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from brain.actions import ACTION_NAMES
from brain.agent import BrainAgent
from brain.encoder import OBSERVATION_SCHEMA_VERSION, OBSERVATION_SIZE
from brain.server import BrainServer


class BrainServerIntegrationTests(unittest.TestCase):
    def test_observations_return_actions_and_create_transitions(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database_path = root / "memory.sqlite3"
            agent = BrainAgent(
                seed=42,
                checkpoint_path=root / "baseline.pt",
                trained_checkpoint_path=root / "trained.pt",
            )
            server = BrainServer(0, database_path, agent)
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()

            try:
                with socket.create_connection(server.server_address, timeout=5) as client:
                    client.settimeout(5)
                    with client.makefile("rwb") as stream:
                        def send_message(message: dict) -> dict:
                            stream.write((json.dumps(message) + "\n").encode("utf-8"))
                            stream.flush()
                            return json.loads(stream.readline().decode("utf-8"))

                        base = {
                            "protocol_version": 1,
                            "agent_id": "test-agent",
                            "run_id": "test-run",
                            "sent_at_ms": 1_798_000_000_000,
                        }

                        reply = send_message({
                            **base,
                            "message_type": "event",
                            "sequence": 1,
                            "payload": {"event_type": "run_started"},
                        })
                        self.assertTrue(reply["ok"])

                        first_observation = {
                            "position": {"x": 0.0, "y": 64.0, "z": 0.0},
                            "health": 20,
                            "hunger": 20,
                            "orientation": {"yaw": 0.0, "pitch": 0.0},
                            "velocity": {"x": 0.0, "y": 0.0, "z": 0.0},
                            "on_ground": True,
                            "environment": {"block_below": "grass_block"},
                            "nearby_entities": [],
                        }
                        reply = send_message({
                            **base,
                            "message_type": "observation",
                            "sequence": 2,
                            "sent_at_ms": 1_798_000_000_050,
                            "payload": first_observation,
                        })
                        self.assertTrue(reply["ok"])
                        self.assertIn(reply["action"]["name"], ACTION_NAMES)

                        reply = send_message({
                            **base,
                            "message_type": "event",
                            "sequence": 3,
                            "sent_at_ms": 1_798_000_000_100,
                            "payload": {
                                "event_type": "neural_action_attempted",
                                "source": "neural_policy",
                                "action_name": reply["action"]["name"],
                                "attempted": True,
                                "observation_sequence": 2,
                            },
                        })
                        self.assertTrue(reply["ok"])

                        second_observation = {
                            **first_observation,
                            "position": {"x": 4.5, "y": 64.0, "z": 0.0},
                        }
                        reply = send_message({
                            **base,
                            "message_type": "observation",
                            "sequence": 4,
                            "sent_at_ms": 1_798_000_001_050,
                            "payload": second_observation,
                        })
                        self.assertTrue(reply["ok"])
                        self.assertIn("action", reply)

                        reply = send_message({
                            **base,
                            "message_type": "event",
                            "sequence": 5,
                            "sent_at_ms": 1_798_000_001_100,
                            "payload": {
                                "event_type": "neural_action_attempted",
                                "source": "neural_policy",
                                "action_name": reply["action"]["name"],
                                "attempted": True,
                                "observation_sequence": 4,
                            },
                        })
                        self.assertTrue(reply["ok"])

                        reply = send_message({
                            **base,
                            "message_type": "event",
                            "sequence": 6,
                            "sent_at_ms": 1_798_000_002_000,
                            "payload": {"event_type": "death"},
                        })
                        self.assertTrue(reply["ok"])

                        reply = send_message({
                            **base,
                            "message_type": "event",
                            "sequence": 7,
                            "sent_at_ms": 1_798_000_002_050,
                            "payload": {"event_type": "run_ended"},
                        })
                        self.assertTrue(reply["ok"])
            finally:
                server.shutdown()
                server.server_close()
                worker.join(timeout=5)
                self.assertFalse(worker.is_alive(), "Brain server did not stop.")

            # The handler's SQLite connection has closed; inspect durable rows
            # from a fresh connection after the TCP request thread has ended.
            connection = sqlite3.connect(database_path)
            try:
                transitions = connection.execute(
                    """
                    SELECT observation_sequence, reward, done, action_name
                    FROM transitions
                    ORDER BY observation_sequence
                    """
                ).fetchall()
                self.assertEqual(len(transitions), 2)
                self.assertEqual(transitions[0][0], 2)
                self.assertAlmostEqual(transitions[0][1], 0.99)
                self.assertEqual(transitions[0][2], 0)
                self.assertEqual(transitions[1][0], 4)
                self.assertEqual(transitions[1][2], 1)

                decisions = connection.execute(
                    """
                    SELECT observation_sequence, policy_context_json
                    FROM decisions
                    ORDER BY observation_sequence
                    """
                ).fetchall()
                self.assertEqual(len(decisions), 2)
                policy_context = json.loads(decisions[0][1])
                self.assertEqual(policy_context["encoder_schema_version"], OBSERVATION_SCHEMA_VERSION)
                self.assertEqual(policy_context["observation_size"], OBSERVATION_SIZE)
                self.assertTrue(policy_context["training_enabled"])
                self.assertEqual(policy_context["seed"], 42)
                self.assertEqual(policy_context["temperature"], 1.0)
                self.assertIsInstance(policy_context["checkpoint_status"], str)
                self.assertEqual(len(policy_context["memory_features"]), 10)
                self.assertEqual(len(policy_context["entity_features"]), 32)
            finally:
                connection.close()


    def test_safety_override_preserves_prior_rollout_and_excludes_overridden_action(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database_path = root / "memory.sqlite3"
            agent = BrainAgent(
                seed=42,
                checkpoint_path=root / "baseline.pt",
                trained_checkpoint_path=root / "trained.pt",
            )
            agent.trainer.rollout_size = 8
            server = BrainServer(0, database_path, agent)
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()

            try:
                with socket.create_connection(server.server_address, timeout=5) as client:
                    client.settimeout(5)
                    with client.makefile("rwb") as stream:
                        def send_message(sequence: int, message_type: str, payload: dict) -> dict:
                            message = {
                                "protocol_version": 1,
                                "agent_id": "test-agent",
                                "run_id": "safety-test-run",
                                "sequence": sequence,
                                "sent_at_ms": 1_798_000_000_000 + sequence * 1000,
                                "message_type": message_type,
                                "payload": payload,
                            }
                            stream.write((json.dumps(message) + "\n").encode("utf-8"))
                            stream.flush()
                            return json.loads(stream.readline().decode("utf-8"))

                        observation_a = {
                            "position": {"x": 0.0, "y": 64.0, "z": 0.0},
                            "health": 20,
                            "hunger": 20,
                            "orientation": {"yaw": 0.0, "pitch": 0.0},
                            "velocity": {"x": 0.0, "y": 0.0, "z": 0.0},
                            "on_ground": True,
                            "environment": {"block_below": "grass_block"},
                            "nearby_entities": [],
                        }
                        observation_b = {
                            **observation_a,
                            "position": {"x": 4.5, "y": 64.0, "z": 0.0},
                        }
                        observation_c = {
                            **observation_a,
                            "position": {"x": 9.0, "y": 64.0, "z": 0.0},
                        }

                        self.assertTrue(
                            send_message(1, "event", {"event_type": "run_started"})["ok"]
                        )
                        observation_a_reply = send_message(2, "observation", observation_a)
                        self.assertTrue(observation_a_reply["ok"])
                        action_a = observation_a_reply["action"]["name"]
                        self.assertTrue(
                            send_message(3, "event", {
                                "event_type": "neural_action_attempted",
                                "source": "neural_policy",
                                "action_name": action_a,
                                "attempted": True,
                                "observation_sequence": 2,
                            })["ok"]
                        )
                        observation_b_reply = send_message(4, "observation", observation_b)
                        self.assertTrue(observation_b_reply["ok"])
                        self.assertEqual(len(agent.trainer.rollout), 1)

                        action_b = observation_b_reply["action"]["name"]
                        self.assertTrue(
                            send_message(5, "event", {
                                "event_type": "neural_action_attempted",
                                "source": "neural_policy",
                                "action_name": action_b,
                                "attempted": True,
                                "observation_sequence": 4,
                            })["ok"]
                        )
                        self.assertTrue(
                            send_message(6, "observation", observation_c)["ok"]
                        )
                        self.assertEqual(len(agent.trainer.rollout), 2)

                        override = send_message(
                            7,
                            "event",
                            {
                                "event_type": "safety_override",
                                "policy_action": "forward",
                                "executed_action": "strafe_left",
                                "reason": "unsafe_path_forward",
                                "observation_sequence": 6,
                            },
                        )
                        self.assertTrue(override["ok"])
                        self.assertEqual(len(agent.trainer.rollout), 2)
                        self.assertTrue(agent.trainer.rollout[1]["trajectory_end"])

                        observation_d = {
                            **observation_a,
                            "position": {"x": 13.5, "y": 64.0, "z": 0.0},
                        }
                        self.assertTrue(
                            send_message(8, "observation", observation_d)["ok"]
                        )
                        # The overridden action is persisted to SQLite but is not
                        # appended to PPO. The earlier two valid samples remain.
                        self.assertEqual(len(agent.trainer.rollout), 2)

                        self.assertTrue(
                            send_message(9, "event", {"event_type": "run_ended"})["ok"]
                        )
            finally:
                server.shutdown()
                server.server_close()
                worker.join(timeout=5)
                self.assertFalse(worker.is_alive(), "Brain server did not stop.")

            connection = sqlite3.connect(database_path)
            try:
                transitions = connection.execute(
                    "SELECT COUNT(*) FROM transitions"
                ).fetchone()[0]
                self.assertEqual(transitions, 3)
            finally:
                connection.close()

            self.assertEqual(agent.trainer.update_count, 1)
            self.assertEqual(agent.trainer.total_timesteps, 2)
            self.assertTrue(Path(root / "trained.pt").exists())


    def test_rejected_policy_actions_are_excluded_from_ppo(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database_path = root / "memory.sqlite3"
            agent = BrainAgent(
                seed=42,
                checkpoint_path=root / "baseline.pt",
                trained_checkpoint_path=root / "trained.pt",
            )
            agent.trainer.rollout_size = 8
            server = BrainServer(0, database_path, agent)
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()

            try:
                with socket.create_connection(server.server_address, timeout=5) as client:
                    client.settimeout(5)
                    with client.makefile("rwb") as stream:
                        def send_message(sequence: int, message_type: str, payload: dict) -> dict:
                            message = {
                                "protocol_version": 1,
                                "agent_id": "test-agent",
                                "run_id": "rejected-actions-test-run",
                                "sequence": sequence,
                                "sent_at_ms": 1_798_000_000_000 + sequence * 1000,
                                "message_type": message_type,
                                "payload": payload,
                            }
                            stream.write((json.dumps(message) + "\n").encode("utf-8"))
                            stream.flush()
                            return json.loads(stream.readline().decode("utf-8"))

                        observation = {
                            "position": {"x": 0.0, "y": 64.0, "z": 0.0},
                            "health": 20,
                            "hunger": 20,
                            "orientation": {"yaw": 0.0, "pitch": 0.0},
                            "velocity": {"x": 0.0, "y": 0.0, "z": 0.0},
                            "on_ground": True,
                            "environment": {"block_below": "grass_block"},
                            "nearby_entities": [],
                        }

                        self.assertTrue(
                            send_message(1, "event", {"event_type": "run_started"})["ok"]
                        )
                        first_reply = send_message(2, "observation", observation)
                        self.assertTrue(first_reply["ok"])

                        # A stale rejection must not invalidate the current decision.
                        stale_rejection = send_message(
                            3,
                            "event",
                            {
                                "event_type": "movement_action_rejected",
                                "policy_action": "forward",
                                "observation_sequence": 1,
                                "reason": "stale_event",
                            },
                        )
                        self.assertTrue(stale_rejection["ok"])
                        self.assertTrue(send_message(4, "event", {
                            "event_type": "neural_action_attempted",
                            "source": "neural_policy",
                            "action_name": first_reply["action"]["name"],
                            "attempted": True,
                            "observation_sequence": 2,
                        })["ok"])
                        self.assertTrue(send_message(5, "observation", observation)["ok"])
                        self.assertEqual(len(agent.trainer.rollout), 1)
                        self.assertFalse(agent.trainer.rollout[0]["trajectory_end"])

                        control_override = send_message(
                            6,
                            "event",
                            {
                                "event_type": "control_override",
                                "controller": "goal_pathfinder",
                                "policy_action": "forward",
                                "observation_sequence": 5,
                                "reason": "goal_navigation",
                            },
                        )
                        self.assertTrue(control_override["ok"])
                        self.assertTrue(send_message(7, "observation", observation)["ok"])
                        self.assertEqual(len(agent.trainer.rollout), 1)
                        self.assertTrue(agent.trainer.rollout[0]["trajectory_end"])

                        action_rejection = send_message(
                            8,
                            "event",
                            {
                                "event_type": "action_rejected",
                                "action_name": "eat_food",
                                "observation_sequence": 7,
                                "reason": "world_action_busy",
                            },
                        )
                        self.assertTrue(action_rejection["ok"])
                        self.assertTrue(send_message(9, "observation", observation)["ok"])
                        self.assertEqual(len(agent.trainer.rollout), 1)

                        movement_rejection = send_message(
                            10,
                            "event",
                            {
                                "event_type": "movement_action_rejected",
                                "policy_action": "strafe_left",
                                "observation_sequence": 9,
                                "reason": "movement_control_not_granted",
                            },
                        )
                        self.assertTrue(movement_rejection["ok"])
                        # The first valid action remains buffered; run_ended then
                        # discards this undersized one-sample PPO batch by design.
                        self.assertEqual(len(agent.trainer.rollout), 1)
                        self.assertTrue(
                            send_message(11, "event", {"event_type": "run_ended"})["ok"]
                        )
                        self.assertEqual(len(agent.trainer.rollout), 0)
            finally:
                server.shutdown()
                server.server_close()
                worker.join(timeout=5)
                self.assertFalse(worker.is_alive(), "Brain server did not stop.")

            connection = sqlite3.connect(database_path)
            try:
                transition_count = connection.execute(
                    "SELECT COUNT(*) FROM transitions"
                ).fetchone()[0]
                self.assertEqual(transition_count, 3)
            finally:
                connection.close()

            # The valid transition was buffered, but the undersized partial
            # rollout was discarded instead of being trained at run end.
            self.assertEqual(agent.trainer.update_count, 0)
            self.assertEqual(agent.trainer.total_timesteps, 1)


    def test_sprint_jump_stall_event_is_attached_to_the_matching_attempted_transition(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            database_path = root / "memory.sqlite3"
            agent = BrainAgent(
                seed=42,
                checkpoint_path=root / "baseline.pt",
                trained_checkpoint_path=root / "trained.pt",
            )
            action_name = "sprint_jump"
            action_index = ACTION_NAMES.index(action_name)
            probabilities = [0.0] * len(ACTION_NAMES)
            probabilities[action_index] = 1.0

            def choose_sprint_jump(_observation: dict) -> dict:
                return {
                    "action_name": action_name,
                    "action_index": action_index,
                    "action_parameters": {},
                    "duration_ticks": 8,
                    "log_probability": 0.0,
                    "value_estimate": 0.0,
                    "probabilities": probabilities,
                }

            agent.choose_action = choose_sprint_jump
            server = BrainServer(0, database_path, agent)
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()

            try:
                with socket.create_connection(server.server_address, timeout=5) as client:
                    client.settimeout(5)
                    with client.makefile("rwb") as stream:
                        def send_message(sequence: int, message_type: str, payload: dict) -> dict:
                            message = {
                                "protocol_version": 1,
                                "agent_id": "movement-feedback-agent",
                                "run_id": "movement-feedback-run",
                                "sequence": sequence,
                                "sent_at_ms": 1_798_100_000_000 + sequence * 1000,
                                "message_type": message_type,
                                "payload": payload,
                            }
                            stream.write((json.dumps(message) + "\n").encode("utf-8"))
                            stream.flush()
                            return json.loads(stream.readline().decode("utf-8"))

                        first_observation = {
                            "position": {"x": 0.0, "y": 64.0, "z": 0.0},
                            "health": 20,
                            "hunger": 20,
                            "orientation": {"yaw": 0.0, "pitch": 0.0},
                            "velocity": {"x": 0.0, "y": 0.0, "z": 0.0},
                            "on_ground": True,
                            "environment": {"block_below": "grass_block"},
                            "nearby_entities": [],
                        }
                        self.assertTrue(
                            send_message(1, "event", {"event_type": "run_started"})["ok"]
                        )
                        selected = send_message(2, "observation", first_observation)
                        self.assertTrue(selected["ok"])
                        self.assertEqual(selected["action"]["name"], "sprint_jump")

                        self.assertTrue(send_message(3, "event", {
                            "event_type": "neural_action_attempted",
                            "source": "neural_policy",
                            "action_name": "sprint_jump",
                            "attempted": True,
                            "observation_sequence": 2,
                        })["ok"])
                        self.assertTrue(send_message(4, "event", {
                            "event_type": "policy_movement_stalled",
                            "action_name": "sprint_jump",
                            "movement_group": "forward",
                            "observation_sequence": 2,
                            "consecutive_no_progress_samples": 3,
                        })["ok"])

                        second_observation = {
                            **first_observation,
                            "position": {"x": 0.0, "y": 64.0, "z": 0.0},
                        }
                        self.assertTrue(
                            send_message(5, "observation", second_observation)["ok"]
                        )
                        # This action has not been dispatched by the body, so its
                        # matching-looking stall event must not affect the reward.
                        self.assertTrue(send_message(6, "event", {
                            "event_type": "policy_movement_stalled",
                            "action_name": "sprint_jump",
                            "observation_sequence": 5,
                        })["ok"])
                        self.assertTrue(
                            send_message(7, "event", {"event_type": "death"})["ok"]
                        )
                        self.assertTrue(
                            send_message(8, "event", {"event_type": "run_ended"})["ok"]
                        )
            finally:
                server.shutdown()
                server.server_close()
                worker.join(timeout=5)
                self.assertFalse(worker.is_alive(), "Brain server did not stop.")

            connection = sqlite3.connect(database_path)
            try:
                transitions = connection.execute(
                    """
                    SELECT observation_sequence, reward, reward_components_json, done, action_name
                    FROM transitions
                    ORDER BY observation_sequence
                    """
                ).fetchall()
                self.assertEqual(len(transitions), 2)
                first = transitions[0]
                self.assertEqual(first[0], 2)
                self.assertEqual(first[4], "sprint_jump")
                self.assertAlmostEqual(first[1], -0.21)
                self.assertAlmostEqual(json.loads(first[2])["movement_stall"], -0.20)
                self.assertEqual(first[3], 0)
                self.assertEqual(transitions[1][0], 5)
                self.assertAlmostEqual(transitions[1][1], -8.0)
                self.assertEqual(json.loads(transitions[1][2])["movement_stall"], 0.0)
                self.assertEqual(transitions[1][3], 1)
            finally:
                connection.close()



if __name__ == "__main__":
    unittest.main()
