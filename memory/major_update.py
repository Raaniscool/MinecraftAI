"""Safe entry point for MINEBRAIN's standalone major-update memory tools.

Default mode is read-only preview. SQLite writes require an explicit --apply flag.
This command never starts Minecraft, the brain server, PPO training, or action
selection. Use an isolated/copy database for the first application.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sqlite3
from typing import Any

from memory.consolidation import (
    consolidate_episodes,
    load_episode_candidates,
    select_consolidation_batch,
)
from memory.semantic import (
    mine_semantic_associations,
    preview_semantic_associations,
)


def _table_names(connection: sqlite3.Connection) -> set[str]:
    return {
        str(row["name"])
        for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }


def _database_summary(connection: sqlite3.Connection) -> dict[str, Any]:
    tables = _table_names(connection)
    summary: dict[str, Any] = {
        "sqlite_user_version": int(
            connection.execute("PRAGMA user_version").fetchone()[0]
        ),
        "integrity": str(
            connection.execute("PRAGMA integrity_check").fetchone()[0]
        ),
        "foreign_key_violations": len(
            connection.execute("PRAGMA foreign_key_check").fetchall()
        ),
        "counts": {},
    }
    for table in (
        "agents",
        "runs",
        "records",
        "transitions",
        "important_episodes",
        "episode_consolidation_links",
        "consolidated_memory_clusters",
        "semantic_episode_pairs",
        "semantic_episode_scans",
        "semantic_associations",
    ):
        if table in tables:
            summary["counts"][table] = int(
                connection.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            )
    return summary


def preview_major_update(
    connection: sqlite3.Connection,
    agent_id: str,
    *,
    limit: int = 32,
    episode_limit: int = 512,
) -> dict[str, Any]:
    """Build a read-only view of proposed episodic and semantic consolidation."""
    candidates = load_episode_candidates(
        connection,
        agent_id,
        candidate_limit=episode_limit,
    )
    batch = select_consolidation_batch(
        candidates,
        now_ms=int(datetime.now(timezone.utc).timestamp() * 1000),
        limit=limit,
    )
    semantic = preview_semantic_associations(
        connection,
        agent_id,
        episode_limit=episode_limit,
        pair_limit=limit,
    )
    return {
        "episodic": {
            "candidate_count": len(candidates),
            "selected_count": len(batch),
            "selected": [
                {
                    "memory_id": item.candidate.memory_id,
                    "record_id": item.candidate.record_id,
                    "run_id": item.candidate.run_id,
                    "sequence": item.candidate.sequence,
                    "score": round(item.score, 6),
                    "reason_code": item.candidate.reason_code,
                    "cluster_key": item.candidate.cluster_key,
                    "death_observed": item.candidate.death_observed,
                    "reward": item.candidate.reward,
                    "health_loss": item.candidate.health_loss,
                    "hunger_loss": item.candidate.hunger_loss,
                }
                for item in batch
            ],
        },
        "semantic": semantic,
        "read_only": True,
    }


def run_major_update(
    database: Path,
    agent_id: str,
    *,
    apply: bool = False,
    limit: int = 32,
    episode_limit: int = 512,
    evaluate_world_model: bool = False,
) -> dict[str, Any]:
    """Preview or explicitly apply the new cognitive-memory maintenance layers."""
    if not database.is_file():
        raise FileNotFoundError(f"Database does not exist: {database}")
    if not isinstance(agent_id, str) or not agent_id.strip():
        raise ValueError("agent_id must be a non-empty string.")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 512:
        raise ValueError("limit must be between 1 and 512.")
    if isinstance(episode_limit, bool) or not isinstance(episode_limit, int) or not 1 <= episode_limit <= 10000:
        raise ValueError("episode_limit must be between 1 and 10000.")
    if not isinstance(apply, bool) or not isinstance(evaluate_world_model, bool):
        raise ValueError("apply and evaluate_world_model must be booleans.")

    if apply:
        connection = sqlite3.connect(str(database.resolve()), timeout=10.0)
    else:
        uri = database.resolve().as_uri() + "?mode=ro"
        connection = sqlite3.connect(uri, uri=True, timeout=10.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        before = _database_summary(connection)
        if before["integrity"] != "ok" or before["foreign_key_violations"]:
            raise RuntimeError("Database integrity or foreign-key check failed; refusing maintenance.")

        report: dict[str, Any] = {
            "report_version": 1,
            "agent_id": agent_id,
            "database": str(database.resolve()),
            "mode": "apply" if apply else "preview",
            "created_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "before": before,
            "preview": preview_major_update(
                connection,
                agent_id,
                limit=limit,
                episode_limit=episode_limit,
            ),
        }

        if apply:
            episodic = consolidate_episodes(
                connection,
                agent_id,
                now_ms=int(datetime.now(timezone.utc).timestamp() * 1000),
                limit=limit,
                candidate_limit=episode_limit,
            )
            semantic = mine_semantic_associations(
                connection,
                agent_id,
                episode_limit=episode_limit,
            )
            report["applied"] = {
                "episodic": episodic,
                "semantic": semantic,
            }
        else:
            report["applied"] = None

        if evaluate_world_model:
            from memory.world_model_eval import evaluate_transition_model

            report["world_model_evaluation"] = evaluate_transition_model(
                connection,
                agent_id,
            )

        after = _database_summary(connection)
        report["after"] = after
        report["raw_records_preserved"] = (
            before["counts"].get("records") == after["counts"].get("records")
        )
        report["raw_transitions_preserved"] = (
            before["counts"].get("transitions") == after["counts"].get("transitions")
        )
        report["causal_claims_created"] = 0
        if apply:
            report["write_scope"] = [
                "episode_consolidation_links",
                "consolidated_memory_clusters",
                "semantic_episode_pairs",
                "semantic_episode_scans",
                "semantic_associations",
            ]
        else:
            report["write_scope"] = []
        return report
    finally:
        connection.close()


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=(
            "Preview or explicitly apply MINEBRAIN's standalone episodic and "
            "semantic-memory maintenance tools."
        )
    )
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--agent-id", required=True)
    parser.add_argument("--limit", type=int, default=32)
    parser.add_argument("--episode-limit", type=int, default=512)
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write additive episodic/semantic summaries. Default is read-only.",
    )
    parser.add_argument(
        "--evaluate-world-model",
        action="store_true",
        help="Also run read-only chronological predictive evaluation.",
    )
    parser.add_argument("--output", type=Path, default=None)
    args = parser.parse_args(argv)

    try:
        report = run_major_update(
            args.db,
            args.agent_id,
            apply=args.apply,
            limit=args.limit,
            episode_limit=args.episode_limit,
            evaluate_world_model=args.evaluate_world_model,
        )
    except (OSError, ValueError, RuntimeError, sqlite3.Error) as exc:
        parser.exit(2, f"ERROR: {exc}\n")

    encoded = json.dumps(report, indent=2, sort_keys=True, allow_nan=False)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded + "\n", encoding="utf-8")
        print(f"Report written: {args.output}")
    print(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
