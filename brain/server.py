"""Local TCP server that records experience and returns neural policy actions."""
from __future__ import annotations

import argparse
import json
import logging
import socketserver
import sqlite3
from pathlib import Path
from typing import Any

from .agent import BrainAgent
from memory.store import (
    DEFAULT_DB_PATH,
    open_database,
    record_decision,
    record_message,
)

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
MAX_LINE_BYTES = 1_048_576


class BrainRequestHandler(socketserver.StreamRequestHandler):
    server: "BrainServer"

    def _reply(self, response: dict[str, Any]) -> None:
        encoded = json.dumps(response, separators=(",", ":"), allow_nan=False)
        self.wfile.write((encoded + "\n").encode("utf-8"))
        self.wfile.flush()

    def handle(self) -> None:
        peer = self.client_address
        logging.info("Body connected from %s", peer)
        connection = open_database(self.server.database_path)

        try:
            while True:
                raw_line = self.rfile.readline(MAX_LINE_BYTES + 1)
                if not raw_line:
                    break

                if len(raw_line) > MAX_LINE_BYTES:
                    self._reply(
                        {
                            "ok": False,
                            "error": "Message exceeds the 1 MiB size limit.",
                        }
                    )
                    logging.warning("Rejected oversized message from %s", peer)
                    break

                try:
                    message = json.loads(raw_line.decode("utf-8"))
                    record_id = record_message(connection, message)
                    response: dict[str, Any] = {
                        "ok": True,
                        "sequence": message["sequence"],
                        "record_id": record_id,
                    }

                    if message["message_type"] == "observation":
                        decision = self.server.agent.choose_action(message["payload"])
                        decision_id = record_decision(
                            connection,
                            message["agent_id"],
                            message["run_id"],
                            message["sequence"],
                            decision,
                        )
                        response["decision_id"] = decision_id
                        response["action"] = {
                            "name": decision["action_name"],
                            "duration_ticks": decision["duration_ticks"],
                        }
                        response["policy"] = {
                            "value_estimate": decision["value_estimate"],
                            "probabilities": decision["probabilities"],
                        }
                        logging.info(
                            "Observation %s -> action %s",
                            message["sequence"],
                            decision["action_name"],
                        )
                    else:
                        event_name = message.get("payload", {}).get(
                            "event_type", "unknown"
                        )
                        logging.info("Saved event: %s", event_name)

                    self._reply(response)
                except (
                    UnicodeDecodeError,
                    json.JSONDecodeError,
                    KeyError,
                    TypeError,
                    ValueError,
                    RuntimeError,
                    sqlite3.Error,
                ) as error:
                    self._reply({"ok": False, "error": str(error)})
                    logging.warning("Rejected message from %s: %s", peer, error)
        finally:
            connection.close()
            logging.info("Body disconnected from %s", peer)


class BrainServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    # Wait for request handlers to close their SQLite connections during shutdown.
    daemon_threads = False
    block_on_close = True

    def __init__(
        self,
        port: int,
        database_path: str | Path,
        agent: BrainAgent,
    ) -> None:
        self.database_path = Path(database_path)
        self.agent = agent
        super().__init__((HOST, port), BrainRequestHandler)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run MINEBRAIN's local neural decision and memory service."
    )
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--temperature", type=float, default=1.0)
    parser.add_argument("--checkpoint", type=Path, default=None)
    args = parser.parse_args()

    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535.")

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [BRAIN] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    connection = open_database(args.db)
    connection.close()

    agent = BrainAgent(
        seed=args.seed,
        temperature=args.temperature,
        **({"checkpoint_path": args.checkpoint} if args.checkpoint else {}),
    )
    logging.info("ActorCritic checkpoint: %s", agent.checkpoint_status)
    logging.info("Observation inputs: 12 | discrete actions: 9")
    logging.info("Seed: %s", args.seed if args.seed is not None else "random")

    with BrainServer(args.port, args.db, agent) as server:
        logging.info("Listening only on %s:%s", HOST, args.port)
        logging.info("Database: %s", args.db.resolve())
        try:
            server.serve_forever(poll_interval=0.5)
        except KeyboardInterrupt:
            logging.info("Stopping brain server...")
        finally:
            server.server_close()


if __name__ == "__main__":
    main()
