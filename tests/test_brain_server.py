"""End-to-end test for observation, action, reward, and transition persistence."""
from __future__ import annotations

import json
import socket
import sqlite3
import tempfile
import threading
import unittest
from pathlib import Path

from brain.agent import BrainAgent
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
                        self.assertIn(
                            reply["action"]["name"],
                            {
                                "idle",
                                "forward",
                                "backward",
                                "strafe_left",
                                "strafe_right",
                                "jump",
                                "forward_jump",
                                "look_left",
                                "look_right",
                            },
                        )

                        second_observation = {
                            **first_observation,
                            "position": {"x": 4.5, "y": 64.0, "z": 0.0},
                        }
                        reply = send_message({
                            **base,
                            "message_type": "observation",
                            "sequence": 3,
                            "sent_at_ms": 1_798_000_001_050,
                            "payload": second_observation,
                        })
                        self.assertTrue(reply["ok"])
                        self.assertIn("action", reply)

                        reply = send_message({
                            **base,
                            "message_type": "event",
                            "sequence": 4,
                            "sent_at_ms": 1_798_000_002_000,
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
                self.assertEqual(transitions[1][0], 3)
                self.assertEqual(transitions[1][2], 1)
            finally:
                connection.close()


if __name__ == "__main__":
    unittest.main()
