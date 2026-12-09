"""End-to-end test for the local body-to-neural-brain TCP protocol."""
from __future__ import annotations

import json
import socket
import tempfile
import threading
import unittest
from pathlib import Path

from brain.agent import BrainAgent
from brain.server import BrainServer


class BrainServerIntegrationTests(unittest.TestCase):
    def test_observation_receives_neural_action(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            agent = BrainAgent(seed=42, checkpoint_path=root / "checkpoint.pt")
            server = BrainServer(0, root / "memory.sqlite3", agent)
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()

            try:
                with socket.create_connection(server.server_address, timeout=5) as client:
                    client.settimeout(5)

                    # Closing makefile first and the socket second sends EOF to
                    # the handler, allowing its SQLite connection to close.
                    with client.makefile("rwb") as stream:
                        run_event = {
                            "protocol_version": 1,
                            "message_type": "event",
                            "agent_id": "test-agent",
                            "run_id": "test-run",
                            "sequence": 1,
                            "sent_at_ms": 1_798_000_000_000,
                            "payload": {"event_type": "run_started"},
                        }
                        stream.write((json.dumps(run_event) + "\n").encode("utf-8"))
                        stream.flush()
                        event_reply = json.loads(stream.readline().decode("utf-8"))
                        self.assertTrue(event_reply["ok"])

                        observation = {
                            "protocol_version": 1,
                            "message_type": "observation",
                            "agent_id": "test-agent",
                            "run_id": "test-run",
                            "sequence": 2,
                            "sent_at_ms": 1_798_000_000_050,
                            "payload": {
                                "health": 20,
                                "hunger": 20,
                                "orientation": {"yaw": 0.0, "pitch": 0.0},
                                "velocity": {"x": 0.0, "y": 0.0, "z": 0.0},
                                "on_ground": True,
                                "environment": {"block_below": "grass_block"},
                                "nearby_entities": [],
                            },
                        }
                        stream.write((json.dumps(observation) + "\n").encode("utf-8"))
                        stream.flush()
                        response = json.loads(stream.readline().decode("utf-8"))

                        self.assertTrue(response["ok"])
                        self.assertEqual(response["sequence"], 2)
                        self.assertIn(
                            response["action"]["name"],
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
                        self.assertEqual(response["action"]["duration_ticks"], 8)
            finally:
                # All client contexts have exited before the server waits for
                # request threads and the temporary directory is removed.
                server.shutdown()
                server.server_close()
                worker.join(timeout=5)
                self.assertFalse(worker.is_alive(), "Brain server did not stop.")


if __name__ == "__main__":
    unittest.main()
