"""Read-only exporter for complete MINEBRAIN run diagnostics."""
from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import sqlite3
import subprocess
import sys
import tempfile
import zipfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = PROJECT_ROOT / "data" / "minebrain_memory.sqlite3"
DEFAULT_OUTPUT_DIR = PROJECT_ROOT / "diagnostics"
EXPORT_VERSION = "1.0"
MAX_CHECKPOINT_EXPORT_BYTES = 128 * 1024 * 1024
CORE_TABLES = {"agents", "runs", "records", "decisions", "transitions", "training_updates"}
FLUID_FIELDS = (
    "is_in_water", "is_underwater", "nearby_water_fraction",
    "is_in_lava", "eyes_in_lava", "nearby_lava_fraction", "fluid_sample_coverage",
)


def _connect_read_only(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise FileNotFoundError(f"Memory database does not exist: {path}")
    connection = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=15.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA query_only = ON")
    connection.execute("BEGIN")
    return connection


def _table_names(connection: sqlite3.Connection) -> list[str]:
    return [
        str(row["name"])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )
    ]


def _columns(connection: sqlite3.Connection, table: str) -> set[str]:
    safe = table.replace('"', '""')
    return {str(row["name"]) for row in connection.execute(f'PRAGMA table_info("{safe}")')}


def _select_runs(
    connection: sqlite3.Connection, agent_id: str, run_id: str | None, all_runs: bool
) -> list[dict[str, Any]]:
    rows = connection.execute(
        """
        SELECT agent_id, run_id, started_at, ended_at, status
        FROM runs WHERE agent_id = ?
        ORDER BY started_at DESC, run_id DESC
        """,
        (agent_id,),
    ).fetchall()
    available = [dict(row) for row in rows]
    if run_id:
        selected = [row for row in available if row["run_id"] == run_id]
        if not selected:
            raise ValueError(f"Run {run_id!r} was not found for agent {agent_id!r}.")
        return selected
    if all_runs:
        if not available:
            raise ValueError(f"No saved runs were found for agent {agent_id!r}.")
        return available
    if not available:
        raise ValueError(f"No saved runs were found for agent {agent_id!r}.")
    return [available[0]]


def _decode_json_columns(row: sqlite3.Row) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key in row.keys():
        value = row[key]
        if key.endswith("_json") and isinstance(value, str):
            try:
                result[key[:-5]] = json.loads(value)
            except json.JSONDecodeError:
                result[key + "_parse_error"] = value
        else:
            result[key] = value
    return result


def _write_jsonl(archive: zipfile.ZipFile, name: str, rows: Iterable[dict[str, Any]]) -> int:
    count = 0
    with archive.open(name, "w", force_zip64=True) as stream:
        for row in rows:
            line = json.dumps(row, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
            stream.write((line + "\n").encode("utf-8"))
            count += 1
    return count


def _record_rows(
    connection: sqlite3.Connection, agent_id: str, run_ids: list[str], message_type: str
) -> Iterable[dict[str, Any]]:
    marks = ",".join("?" for _ in run_ids)
    query = f"""
        SELECT record_id, agent_id, run_id, sequence, message_type,
               sent_at_ms, recorded_at, payload_json
        FROM records
        WHERE agent_id = ? AND run_id IN ({marks}) AND message_type = ?
        ORDER BY run_id, sequence
    """
    for row in connection.execute(query, (agent_id, *run_ids, message_type)):
        try:
            payload = json.loads(row["payload_json"])
        except json.JSONDecodeError:
            payload = {"_raw_payload_json": row["payload_json"]}
        yield {
            "record_id": row["record_id"], "agent_id": row["agent_id"],
            "run_id": row["run_id"], "sequence": row["sequence"],
            "message_type": row["message_type"], "sent_at_ms": row["sent_at_ms"],
            "recorded_at": row["recorded_at"], "payload": payload,
        }


def _scoped_table_rows(
    connection: sqlite3.Connection, table: str, agent_id: str, run_ids: list[str]
) -> Iterable[dict[str, Any]]:
    cols = _columns(connection, table)
    clauses: list[str] = []
    params: list[Any] = []
    if "agent_id" in cols:
        clauses.append('"agent_id" = ?')
        params.append(agent_id)
    if "run_id" in cols:
        if not run_ids:
            return
        marks = ",".join("?" for _ in run_ids)
        clauses.append(f'"run_id" IN ({marks})')
        params.extend(run_ids)
    safe = table.replace('"', '""')
    where = " WHERE " + " AND ".join(clauses) if clauses else ""
    for row in connection.execute(f'SELECT * FROM "{safe}"{where}', tuple(params)):
        yield _decode_json_columns(row)


def _git_value(*args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", *args], cwd=PROJECT_ROOT, check=True, capture_output=True,
            text=True, timeout=3,
        )
        return result.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None


def _source_constant(relative_path: str, name: str) -> int | str | None:
    path = PROJECT_ROOT / relative_path
    if not path.is_file():
        return None
    try:
        source = path.read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(
        rf"(?m)^\s*{re.escape(name)}\s*=\s*(\d+|['\"][^'\"]+['\"])", source
    )
    if not match:
        return None
    value = match.group(1)
    return int(value) if value.isdigit() else value[1:-1]


def _sha256_file(path: Path) -> str | None:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as stream:
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def _checkpoint_inventory(include_contents: bool) -> tuple[list[dict[str, Any]], list[tuple[str, bytes]]]:
    folder = PROJECT_ROOT / "checkpoints"
    if not folder.is_dir():
        return [], []
    metadata: list[dict[str, Any]] = []
    included: list[tuple[str, bytes]] = []
    total_bytes = 0
    for path in sorted(folder.iterdir()):
        if not path.is_file() or path.suffix.lower() not in {".pt", ".pth", ".ckpt"}:
            continue
        before = path.stat()
        content: bytes | None = None
        omission: str | None = None
        if include_contents:
            if total_bytes + before.st_size > MAX_CHECKPOINT_EXPORT_BYTES:
                omission = "128 MiB total checkpoint export limit"
            else:
                content = path.read_bytes()
                after_read = path.stat()
                if before.st_size != after_read.st_size or before.st_mtime_ns != after_read.st_mtime_ns:
                    content = None
                    omission = "checkpoint changed while being read"
        after = path.stat()
        item = {
            "name": path.name,
            "size_bytes": after.st_size,
            "modified_at": datetime.fromtimestamp(after.st_mtime, tz=timezone.utc).isoformat(),
            "sha256": hashlib.sha256(content).hexdigest() if content is not None else _sha256_file(path),
            "contents_included": False,
        }
        if content is not None:
            included.append((f"checkpoints/{path.name}", content))
            total_bytes += len(content)
            item["contents_included"] = True
        elif omission:
            item["omission_reason"] = omission
        metadata.append(item)
    return metadata, included


def _schema_sql(connection: sqlite3.Connection) -> str:
    rows = connection.execute(
        "SELECT type, name, sql FROM sqlite_master "
        "WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%' ORDER BY type, name"
    ).fetchall()
    return "\n\n".join(f"-- {row['type']}: {row['name']}\n{row['sql']};" for row in rows) + "\n"


def _export_git_metadata() -> dict[str, Any]:
    status = _git_value("status", "--porcelain")
    return {
        "branch": _git_value("branch", "--show-current"),
        "commit": _git_value("rev-parse", "HEAD"),
        "working_tree_dirty": bool(status) if status is not None else None,
    }


def export_diagnostics(
    database_path: str | Path = DEFAULT_DB_PATH,
    *,
    agent_id: str = "minebrain-001",
    run_id: str | None = None,
    all_runs: bool = False,
    output_dir: str | Path = DEFAULT_OUTPUT_DIR,
    include_checkpoints: bool = False,
) -> Path:
    """Build a run-scoped ZIP from a read-only SQLite snapshot."""
    db_path = Path(database_path).expanduser()
    destination = Path(output_dir).expanduser()
    destination.mkdir(parents=True, exist_ok=True)
    connection = _connect_read_only(db_path)
    temporary_path: Path | None = None
    try:
        tables = _table_names(connection)
        missing = {"runs", "records"} - set(tables)
        if missing:
            raise RuntimeError(f"Not a supported MINEBRAIN database; missing tables: {sorted(missing)}")
        selected_runs = _select_runs(connection, agent_id, run_id, all_runs)
        run_ids = [str(row["run_id"]) for row in selected_runs]
        label = re.sub(r"[^A-Za-z0-9_.-]+", "-", run_ids[0])
        if len(run_ids) > 1:
            label += f"-plus-{len(run_ids) - 1}-runs"
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        output_path = destination / f"minebrain-diagnostics-{label}-{stamp}.zip"

        event_types: Counter[str] = Counter()
        fluid_presence: Counter[str] = Counter()
        decision_rows = list(_scoped_table_rows(connection, "decisions", agent_id, run_ids)) if "decisions" in tables else []
        transition_rows = list(_scoped_table_rows(connection, "transitions", agent_id, run_ids)) if "transitions" in tables else []
        training_rows = list(_scoped_table_rows(connection, "training_updates", agent_id, run_ids)) if "training_updates" in tables else []
        action_counts = Counter(str(row.get("action_name", "unknown")) for row in decision_rows)
        rewards = [float(row["reward"]) for row in transition_rows if isinstance(row.get("reward"), (int, float))]

        def observations() -> Iterable[dict[str, Any]]:
            for row in _record_rows(connection, agent_id, run_ids, "observation"):
                payload = row.get("payload", {})
                env = payload.get("environment", {})
                if not isinstance(env, dict):
                    env = {}
                for field in FLUID_FIELDS:
                    if env.get(field, payload.get(field)) is not None:
                        fluid_presence[field] += 1
                yield row

        def events() -> Iterable[dict[str, Any]]:
            for row in _record_rows(connection, agent_id, run_ids, "event"):
                payload = row.get("payload", {})
                event_types[str(payload.get("event_type", "unknown"))] += 1
                yield row

        checkpoint_meta, checkpoint_files = _checkpoint_inventory(include_checkpoints)
        db_size = db_path.stat().st_size
        schema_version = int(connection.execute("PRAGMA user_version").fetchone()[0])
        journal_mode = str(connection.execute("PRAGMA journal_mode").fetchone()[0])

        import_counts: dict[str, int] = {}
        counts = {
            "observations": 0, "events": 0, "decisions": len(decision_rows),
            "transitions": len(transition_rows), "training_updates": len(training_rows),
        }
        with tempfile.NamedTemporaryFile(
            prefix="minebrain-diagnostics-", suffix=".tmp", dir=destination, delete=False
        ) as temp_file:
            temporary_path = Path(temp_file.name)

        with zipfile.ZipFile(
            temporary_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6
        ) as archive:
            counts["observations"] = _write_jsonl(archive, "observations.jsonl", observations())
            counts["events"] = _write_jsonl(archive, "events.jsonl", events())
            _write_jsonl(archive, "decisions.jsonl", decision_rows)
            _write_jsonl(archive, "transitions.jsonl", transition_rows)
            _write_jsonl(archive, "training_updates.jsonl", training_rows)
            _write_jsonl(archive, "runs.jsonl", selected_runs)
            if "agents" in tables:
                _write_jsonl(
                    archive, "agents.jsonl",
                    _scoped_table_rows(connection, "agents", agent_id, run_ids),
                )

            for table in tables:
                if table in CORE_TABLES:
                    continue
                import_counts[table] = _write_jsonl(
                    archive, f"tables/{table}.jsonl",
                    _scoped_table_rows(connection, table, agent_id, run_ids),
                )
            archive.writestr("schema.sql", _schema_sql(connection))
            for name, content in checkpoint_files:
                archive.writestr(name, content)

            git = _export_git_metadata()
            manifest = {
                "export_version": EXPORT_VERSION,
                "generated_at_utc": datetime.now(timezone.utc).isoformat(),
                "agent_id": agent_id,
                "selected_runs": selected_runs,
                "database": {
                    "path_at_export": str(db_path.resolve()),
                    "size_bytes_at_export": db_size,
                    "sqlite_schema_version": schema_version,
                    "journal_mode": journal_mode,
                    "read_only": True,
                },
                "source": {
                    **git,
                    "observation_schema_version": _source_constant("brain/encoder.py", "OBSERVATION_SCHEMA_VERSION"),
                    "model_version": _source_constant("brain/agent.py", "MODEL_VERSION"),
                    "python_version": sys.version,
                    "platform": platform.platform(),
                },
                "counts": counts,
                "event_type_counts": dict(sorted(event_types.items())),
                "decision_action_counts": dict(sorted(action_counts.items(), key=lambda pair: (-pair[1], pair[0]))),
                "fluid_field_observation_counts": dict(sorted(fluid_presence.items())),
                "transition_reward_summary": {
                    "count": len(rewards),
                    "sum": sum(rewards),
                    "mean": sum(rewards) / len(rewards) if rewards else None,
                },
                "auxiliary_table_counts": import_counts,
                "tables_in_database": tables,
                "checkpoints": {
                    "contents_requested": include_checkpoints,
                    "contents": checkpoint_meta,
                },
            }
            archive.writestr(
                "manifest.json",
                json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
            )

            summary = [
                "# MINEBRAIN diagnostic export", "",
                f"- Agent: {agent_id}",
                f"- Generated: {manifest['generated_at_utc']}",
                f"- Database schema: {schema_version}",
                f"- Source commit: {git['commit'] or 'unavailable'}",
                f"- Observation schema: {manifest['source']['observation_schema_version'] or 'unknown'}",
                f"- Model version: {manifest['source']['model_version'] or 'unknown'}",
                "", "## Selected run(s)", "",
            ]
            for run in selected_runs:
                summary.append(
                    f"- {run['run_id']}: {run['status']}; started {run['started_at']}; "
                    f"ended {run['ended_at'] or 'not ended'}"
                )
            summary.extend([
                "", "## Record counts", "",
                f"- Observations: {counts['observations']}",
                f"- Events: {counts['events']}",
                f"- Policy decisions: {counts['decisions']}",
                f"- Experience transitions: {counts['transitions']}",
                f"- PPO training updates: {counts['training_updates']}",
                "", "## Event types", "",
            ])
            summary.extend([f"- {key}: {value}" for key, value in sorted(event_types.items())] or ["- No events stored."])
            summary.extend(["", "## Policy decisions", ""])
            summary.extend([
                f"- {key}: {value}"
                for key, value in sorted(action_counts.items(), key=lambda pair: (-pair[1], pair[0]))
            ] or ["- No policy decisions stored."])
            summary.extend([
                "", "## Environmental perception coverage", "",
                "Counts mean a non-null field was present, not that its value was true.",
            ])
            summary.extend([
                f"- {key}: {value}/{counts['observations']}"
                for key, value in sorted(fluid_presence.items())
            ] or ["- No fluid-perception fields found."])
            reward_mean = sum(rewards) / len(rewards) if rewards else None
            summary.extend([
                "", "## Experience and learning", "",
                f"- Transition reward sum: {sum(rewards):.6f}",
                f"- Mean transition reward: {reward_mean if reward_mean is not None else 'not available'}",
                f"- Auxiliary memory tables: {json.dumps(import_counts, sort_keys=True)}",
                "", "## Checkpoints", "",
                "Checkpoint filenames, sizes, modification times, and SHA-256 hashes are in manifest.json. "
                "Weights are included only when --include-checkpoints was used.",
                "", "## Interpretation limits", "",
                "- An observation records what the body reported; it does not prove the sensor was correct.",
                "- A policy decision records the selected action; it does not prove the body completed it.",
                "- Body events record execution outcomes where available.",
                "- Stored transitions and rewards do not by themselves prove durable skill acquisition or causal learning.",
                "- The archive contains committed records visible in the SQLite snapshot taken at export start.",
                "",
            ])
            archive.writestr("summary.md", "\n".join(summary))
            archive.writestr(
                "README.txt",
                "MINEBRAIN DIAGNOSTIC ARCHIVE\n============================\n\n"
                "Upload this ZIP as-is when asking for a session review.\n"
                "summary.md is the readable overview; manifest.json records run, code,\n"
                "schema, count, and checkpoint metadata.\n\n"
                "observations.jsonl and events.jsonl contain complete stored payloads.\n"
                "decisions.jsonl contains policy outputs and policy context.\n"
                "transitions.jsonl contains action/reward/next-observation links.\n"
                "training_updates.jsonl contains PPO metrics; tables/ contains other\n"
                "agent/run-scoped memory tables; schema.sql documents the DB schema.\n\n"
                "This export is read-only and does not pause MINEBRAIN, change its\n"
                "policy, migrate the DB, or modify checkpoint files.\n"
            )

        temporary_path.replace(output_path)
        return output_path
    except Exception:
        if temporary_path and temporary_path.exists():
            temporary_path.unlink()
        raise
    finally:
        connection.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Export a read-only MINEBRAIN diagnostic ZIP from SQLite."
    )
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH, help="SQLite memory database path.")
    parser.add_argument("--agent-id", default="minebrain-001", help="Agent ID to export.")
    parser.add_argument("--run-id", default=None, help="Export one exact run ID.")
    parser.add_argument("--all-runs", action="store_true", help="Export all saved runs for this agent.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR, help="ZIP output directory.")
    parser.add_argument(
        "--include-checkpoints", action="store_true",
        help="Include stable checkpoint files, up to 128 MiB total; hashes are always included.",
    )
    args = parser.parse_args(argv)
    if args.run_id and args.all_runs:
        parser.error("--run-id and --all-runs cannot be combined.")
    try:
        output = export_diagnostics(
            args.db, agent_id=args.agent_id, run_id=args.run_id,
            all_runs=args.all_runs, output_dir=args.output_dir,
            include_checkpoints=args.include_checkpoints,
        )
    except (OSError, sqlite3.Error, RuntimeError, ValueError) as error:
        print(f"Diagnostic export failed: {error}", file=sys.stderr)
        return 1
    print(f"Diagnostic export created: {output.resolve()}")
    print("Upload this ZIP here for a complete stored-session review.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
