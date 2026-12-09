"""Local JSON Lines TCP receiver for MINEBRAIN memory.

The listener is deliberately fixed to 127.0.0.1. It must not be exposed to
a LAN or the public internet.
"""
from __future__ import annotations

import argparse
import json
import logging
import socketserver
import sqlite3
from pathlib import Path
from typing import Any

from .store import DEFAULT_DB_PATH, open_database, record_message

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
MAX_LINE_BYTES = 1_048_576


class MemoryRequestHandler(socketserver.StreamRequestHandler):
    server: "MemoryServer"

    def _reply(self, response: dict[str, Any]) -> None:
        encoded = json.dumps(response, separators=(",", ":"), allow_nan=False)
        self.wfile.write((encoded + "\n").encode("utf-8"))
        self.wfile.flush()

    def handle(self) -> None:
        peer = self.client_address
        logging.info("Bridge connected from %s", peer)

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
                    decoded = raw_line.decode("utf-8")
                    message = json.loads(decoded)
                    record_id = record_message(connection, message)
                    self._reply(
                        {
                            "ok": True,
                            "sequence": message["sequence"],
                            "record_id": record_id,
                        }
                    )
                    logging.info(
                        "Saved %s #%s for %s",
                        message["message_type"],
                        message["sequence"],
                        message["agent_id"],
                    )
                except (
                    UnicodeDecodeError,
                    json.JSONDecodeError,
                    KeyError,
                    TypeError,
                    ValueError,
                    sqlite3.Error,
                ) as error:
                    self._reply({"ok": False, "error": str(error)})
                    logging.warning("Rejected message from %s: %s", peer, error)
        finally:
            connection.close()
            logging.info("Bridge disconnected from %s", peer)


class MemoryServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, port: int, database_path: str | Path):
        self.database_path = Path(database_path)
        super().__init__((HOST, port), MemoryRequestHandler)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run MINEBRAIN's localhost SQLite memory receiver."
    )
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument(
        "--db",
        type=Path,
        default=DEFAULT_DB_PATH,
        help="Database path (default: data/minebrain_memory.sqlite3)",
    )
    args = parser.parse_args()

    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535.")

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [MEMORY] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    # Create and verify the database before opening the network listener.
    connection = open_database(args.db)
    connection.close()

    with MemoryServer(args.port, args.db) as server:
        logging.info("Listening only on %s:%s", HOST, args.port)
        logging.info("Database: %s", args.db.resolve())
        try:
            server.serve_forever(poll_interval=0.5)
        except KeyboardInterrupt:
            logging.info("Stopping memory receiver...")
        finally:
            server.server_close()


if __name__ == "__main__":
    main()
