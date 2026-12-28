"""Auditable, non-destructive episodic-memory consolidation.

This module builds a longer-lived summary layer from important-episode references.
It never deletes raw records and never treats temporal association as causation.
Preview is read-only; persistence requires an explicit call or the CLI --apply flag.
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sqlite3
from typing import Any
import zlib

CONSOLIDATION_VERSION = 2
DEFAULT_HALF_LIFE_MS = 30 * 24 * 60 * 60 * 1000
MINIMUM_AGE_WEIGHT = 0.25
MAX_PAYLOAD_BYTES = 8 * 1024 * 1024
WEIGHTS = {
    "salience": 0.27,
    "surprise": 0.20,
    "reward_magnitude": 0.20,
    "health_impact": 0.12,
    "hunger_impact": 0.08,
    "novelty": 0.08,
    "recurrence": 0.05,
}


MAX_RECALL_CANDIDATES = 2048


@dataclass(frozen=True, slots=True)
class EpisodeCandidate:
    memory_id: int
    record_id: int
    agent_id: str
    run_id: str
    sequence: int
    occurred_at_ms: int
    salience: float
    surprise: float
    reason_code: str
    reward: float
    health_loss: float
    hunger_loss: float
    death_observed: bool
    action_name: str | None
    action_parameters: dict[str, Any]
    entity_type_ids: tuple[int, ...]
    entity_names: tuple[str, ...]
    entity_support: int
    context: dict[str, Any]
    cluster_key: str


@dataclass(frozen=True, slots=True)
class ScoredEpisode:
    candidate: EpisodeCandidate
    score: float
    signals: dict[str, float]
    age_ms: int


def _finite(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    number = float(value)
    return number if math.isfinite(number) else default


def _bounded(value: Any) -> float:
    return max(0.0, min(1.0, _finite(value)))


def _json_object(value: Any) -> dict[str, Any]:
    if not isinstance(value, str):
        return {}
    try:
        decoded = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return decoded if isinstance(decoded, dict) else {}


def _decode_payload(row: sqlite3.Row) -> dict[str, Any]:
    payload_json = row["payload_json"]
    codec = row["payload_codec"] if "payload_codec" in row.keys() else None
    compressed = row["payload_zlib"] if "payload_zlib" in row.keys() else None
    if codec in (None, "", "none"):
        raw = payload_json
    elif codec == "zlib-json-v1":
        if not isinstance(compressed, (bytes, bytearray, memoryview)):
            raise ValueError("Compressed record is missing its zlib payload.")
        decoder = zlib.decompressobj()
        decoded = decoder.decompress(bytes(compressed), MAX_PAYLOAD_BYTES + 1)
        if len(decoded) > MAX_PAYLOAD_BYTES or decoder.unconsumed_tail:
            raise ValueError("Decompressed observation exceeds the 8 MiB safety limit.")
        decoded += decoder.flush()
        if len(decoded) > MAX_PAYLOAD_BYTES:
            raise ValueError("Decompressed observation exceeds the 8 MiB safety limit.")
        raw = decoded.decode("utf-8")
    else:
        raise ValueError(f"Unsupported record payload codec: {codec!r}")
    value = json.loads(raw)
    if not isinstance(value, dict):
        raise ValueError("Observation record payload must decode to an object.")
    return value


def _context_signature(
    payload: dict[str, Any],
    entity_ids: tuple[int, ...],
    entity_names: tuple[str, ...],
) -> dict[str, Any]:
    def clean_label(value: Any) -> str | None:
        return value.strip()[:96] if isinstance(value, str) and value.strip() else None

    environment = payload.get("environment")
    if not isinstance(environment, dict):
        environment = {}
    position = payload.get("position")
    if not isinstance(position, dict):
        position = {}
    x = _finite(position.get("x"), float("nan"))
    z = _finite(position.get("z"), float("nan"))
    region = [math.floor(x / 16.0), math.floor(z / 16.0)] if (
        math.isfinite(x) and math.isfinite(z)
    ) else None
    context = {
        "dimension": clean_label(payload.get("dimension")) or clean_label(environment.get("dimension")),
        "biome": clean_label(payload.get("biome")) or clean_label(environment.get("biome")),
        "block_below": clean_label(payload.get("block_below")) or clean_label(environment.get("block_below")),
        "region_16": region,
        "entity_type_ids": list(entity_ids),
        "entity_names": list(entity_names),
    }
    canonical = json.dumps(context, sort_keys=True, separators=(",", ":"))
    context["cluster_key"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:24]
    return context


def initialize_consolidation_schema(connection: sqlite3.Connection) -> None:
    """Create additive tables without changing PRAGMA user_version or existing rows."""
    with connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS episode_consolidation_links (
                agent_id TEXT NOT NULL,
                run_id TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                source_memory_id INTEGER NOT NULL,
                cluster_key TEXT NOT NULL,
                score REAL NOT NULL CHECK (score >= 0.0 AND score <= 1.0),
                occurred_at_ms INTEGER NOT NULL,
                reward REAL NOT NULL,
                health_loss REAL NOT NULL CHECK (health_loss >= 0.0),
                hunger_loss REAL NOT NULL CHECK (hunger_loss >= 0.0),
                death_observed INTEGER NOT NULL CHECK (death_observed IN (0, 1)),
                entity_type_ids_json TEXT NOT NULL,
                evidence_json TEXT NOT NULL,
                consolidated_at TEXT NOT NULL,
                PRIMARY KEY (agent_id, run_id, sequence),
                FOREIGN KEY (agent_id, run_id, sequence)
                    REFERENCES records(agent_id, run_id, sequence)
            );

            CREATE INDEX IF NOT EXISTS idx_episode_consolidation_cluster
                ON episode_consolidation_links(agent_id, cluster_key, occurred_at_ms);

            CREATE TABLE IF NOT EXISTS consolidated_memory_clusters (
                agent_id TEXT NOT NULL,
                cluster_key TEXT NOT NULL,
                episode_count INTEGER NOT NULL CHECK (episode_count > 0),
                score_sum REAL NOT NULL,
                reward_sum REAL NOT NULL,
                health_loss_sum REAL NOT NULL,
                hunger_loss_sum REAL NOT NULL,
                death_count INTEGER NOT NULL CHECK (death_count >= 0),
                first_seen_ms INTEGER NOT NULL,
                last_seen_ms INTEGER NOT NULL,
                context_json TEXT NOT NULL,
                entity_support_json TEXT NOT NULL,
                representative_memory_ids_json TEXT NOT NULL,
                evidence_basis TEXT NOT NULL,
                causal_claim_allowed INTEGER NOT NULL DEFAULT 0 CHECK (causal_claim_allowed = 0),
                updated_at TEXT NOT NULL,
                PRIMARY KEY (agent_id, cluster_key),
                FOREIGN KEY (agent_id) REFERENCES agents(agent_id)
            );
            """
        )


def _payload_select(connection: sqlite3.Connection) -> str:
    columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(records)")
    }
    compressed = "r.payload_zlib" if "payload_zlib" in columns else "NULL AS payload_zlib"
    codec = "r.payload_codec" if "payload_codec" in columns else "NULL AS payload_codec"
    return f"r.payload_json, {compressed}, {codec}"


def load_episode_candidates(
    connection: sqlite3.Connection,
    agent_id: str,
    *,
    candidate_limit: int = 512,
) -> list[EpisodeCandidate]:
    """Load salient episodes without mutating the database."""
    if not isinstance(agent_id, str) or not agent_id.strip():
        raise ValueError("agent_id must be a non-empty string.")
    if isinstance(candidate_limit, bool) or not isinstance(candidate_limit, int) or not 1 <= candidate_limit <= 10000:
        raise ValueError("candidate_limit must be an integer from 1 to 10000.")

    tables = {
        row["name"] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    required = {"important_episodes", "records", "transitions", "episode_entity_links"}
    if not required.issubset(tables):
        missing = ", ".join(sorted(required - tables))
        raise RuntimeError(f"Database is missing required memory tables: {missing}")

    already_table = "episode_consolidation_links" in tables
    already_join = (
        """
        LEFT JOIN episode_consolidation_links AS prior
          ON prior.agent_id = episode.agent_id
         AND prior.run_id = episode.run_id
         AND prior.sequence = episode.sequence
        """ if already_table else ""
    )
    already_filter = "AND prior.sequence IS NULL" if already_table else ""
    rows = connection.execute(
        f"""
        SELECT episode.memory_id, episode.agent_id, episode.run_id,
               episode.sequence, episode.salience, episode.surprise,
               episode.reason_code, r.record_id, r.sent_at_ms,
               {_payload_select(connection)},
               t.reward, t.reward_components_json, t.done, t.action_name,
               t.action_parameters_json
        FROM important_episodes AS episode
        JOIN records AS r
          ON r.agent_id = episode.agent_id AND r.run_id = episode.run_id
         AND r.sequence = episode.sequence AND r.message_type = 'observation'
        LEFT JOIN transitions AS t
          ON t.agent_id = episode.agent_id AND t.run_id = episode.run_id
         AND t.observation_sequence = episode.sequence
        {already_join}
        WHERE episode.agent_id = ? {already_filter}
        ORDER BY episode.salience DESC, episode.surprise DESC,
                 r.sent_at_ms DESC, episode.memory_id DESC
        LIMIT ?
        """,
        (agent_id, candidate_limit),
    ).fetchall()
    if not rows:
        return []

    memory_ids = [int(row["memory_id"]) for row in rows]
    placeholders = ",".join("?" for _ in memory_ids)
    links = connection.execute(
        f"""
        SELECT memory_id, entity_type_id FROM episode_entity_links
        WHERE agent_id = ? AND memory_id IN ({placeholders})
        ORDER BY memory_id, entity_type_id
        """,
        (agent_id, *memory_ids),
    ).fetchall()
    linked: dict[int, list[int]] = {}
    for link in links:
        linked.setdefault(int(link["memory_id"]), []).append(int(link["entity_type_id"]))
    supports = connection.execute(
        """
        SELECT entity_type_id, COUNT(DISTINCT memory_id) AS support
        FROM episode_entity_links WHERE agent_id = ? GROUP BY entity_type_id
        """,
        (agent_id,),
    ).fetchall()
    support_by_entity = {
        int(row["entity_type_id"]): int(row["support"]) for row in supports
    }

    result: list[EpisodeCandidate] = []
    for row in rows:
        payload = _decode_payload(row)
        ids = set(linked.get(int(row["memory_id"]), []))
        nearby = payload.get("nearby_entities")
        if isinstance(nearby, list):
            for entity in nearby:
                if isinstance(entity, dict):
                    value = entity.get("entity_type_id")
                    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                        ids.add(value)
        entity_ids = tuple(sorted(ids)[:32])
        names: set[str] = set()
        if isinstance(nearby, list):
            for entity in nearby:
                if not isinstance(entity, dict):
                    continue
                for raw_name in (entity.get("name"), entity.get("entity_name")):
                    if isinstance(raw_name, str) and raw_name.strip():
                        name = raw_name.strip().casefold()[:96]
                        if name != "unknown":
                            names.add(name)
                            break
        entity_names = tuple(sorted(names)[:32])
        components = _json_object(row["reward_components_json"])
        reason = str(row["reason_code"])
        death = _finite(components.get("death")) < -0.001 or reason == "terminal_death"
        context = _context_signature(payload, entity_ids, entity_names)
        result.append(
            EpisodeCandidate(
                memory_id=int(row["memory_id"]),
                record_id=int(row["record_id"]),
                agent_id=str(row["agent_id"]),
                run_id=str(row["run_id"]),
                sequence=int(row["sequence"]),
                occurred_at_ms=int(row["sent_at_ms"]),
                salience=_bounded(row["salience"]),
                surprise=_bounded(row["surprise"]),
                reason_code=reason,
                reward=_finite(row["reward"]),
                health_loss=abs(_finite(components.get("health_loss"))),
                hunger_loss=abs(_finite(components.get("hunger_loss"))),
                death_observed=death,
                action_name=str(row["action_name"]) if row["action_name"] is not None else None,
                action_parameters=_json_object(row["action_parameters_json"]),
                entity_type_ids=entity_ids,
                entity_names=entity_names,
                entity_support=max((support_by_entity.get(value, 0) for value in entity_ids), default=0),
                context=context,
                cluster_key=str(context["cluster_key"]),
            )
        )
    return result


def score_episode(
    candidate: EpisodeCandidate,
    *,
    now_ms: int,
    half_life_ms: int = DEFAULT_HALF_LIFE_MS,
) -> ScoredEpisode:
    if isinstance(now_ms, bool) or not isinstance(now_ms, int) or now_ms < 0:
        raise ValueError("now_ms must be a non-negative integer.")
    if now_ms < candidate.occurred_at_ms:
        raise ValueError("now_ms cannot precede the episode timestamp.")
    if isinstance(half_life_ms, bool) or not isinstance(half_life_ms, int) or half_life_ms <= 0:
        raise ValueError("half_life_ms must be a positive integer.")

    signals = {
        "salience": candidate.salience,
        "surprise": candidate.surprise,
        "reward_magnitude": min(abs(candidate.reward) / 4.0, 1.0),
        "health_impact": min(candidate.health_loss / 8.0, 1.0),
        "hunger_impact": min(candidate.hunger_loss / 8.0, 1.0),
        "novelty": 1.0 if candidate.reason_code == "new_entity_association" else 0.0,
        "recurrence": min(math.log1p(candidate.entity_support) / math.log1p(8.0), 1.0),
    }
    base = sum(WEIGHTS[key] * signals[key] for key in WEIGHTS)
    age_ms = now_ms - candidate.occurred_at_ms
    age_weight = max(MINIMUM_AGE_WEIGHT, math.exp(-math.log(2.0) * age_ms / half_life_ms))
    score = min(1.0, max(0.0, base * age_weight + (0.05 if candidate.death_observed else 0.0)))
    return ScoredEpisode(candidate, score, signals, age_ms)


def select_consolidation_batch(
    candidates: list[EpisodeCandidate],
    *,
    now_ms: int,
    limit: int = 64,
    maximum_per_cluster: int = 2,
    half_life_ms: int = DEFAULT_HALF_LIFE_MS,
) -> list[ScoredEpisode]:
    """Choose a high-value, context-diverse batch deterministically."""
    for name, value, upper in (("limit", limit, 512), ("maximum_per_cluster", maximum_per_cluster, 32)):
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= upper:
            raise ValueError(f"{name} must be an integer from 1 to {upper}.")
    scored = [
        score_episode(item, now_ms=now_ms, half_life_ms=half_life_ms)
        for item in candidates
    ]
    scored.sort(key=lambda item: (-item.score, -item.candidate.occurred_at_ms, item.candidate.memory_id))
    selected: list[ScoredEpisode] = []
    counts: dict[str, int] = {}
    for item in scored:
        key = item.candidate.cluster_key
        if counts.get(key, 0) >= maximum_per_cluster:
            continue
        selected.append(item)
        counts[key] = counts.get(key, 0) + 1
        if len(selected) >= limit:
            break
    return selected


def _summary_for(scored: ScoredEpisode) -> tuple[dict[str, Any], dict[str, Any]]:
    item = scored.candidate
    summary = {
        "summary_version": CONSOLIDATION_VERSION,
        "reason_code": item.reason_code,
        "context": {
            "dimension": item.context.get("dimension"),
            "biome": item.context.get("biome"),
            "block_below": item.context.get("block_below"),
            "region_16": item.context.get("region_16"),
            "entity_type_ids": list(item.entity_type_ids),
            "entity_names": list(item.entity_names),
        },
        "action": {"name": item.action_name, "parameters": item.action_parameters},
        "observed_outcome": {
            "reward": item.reward,
            "health_loss": item.health_loss,
            "hunger_loss": item.hunger_loss,
            "death_observed": item.death_observed,
        },
        "evidence_basis": "recorded_episode_and_observed_transition",
        "causal_claim_allowed": False,
    }
    evidence = {
        "summary_version": summary["summary_version"],
        "source_memory_id": item.memory_id,
        "source_record_id": item.record_id,
        "run_id": item.run_id,
        "sequence": item.sequence,
        "occurred_at_ms": item.occurred_at_ms,
        "score": scored.score,
        "score_signals": scored.signals,
        "age_ms_at_consolidation": scored.age_ms,
        "entity_type_ids": list(item.entity_type_ids),
        "entity_names": list(item.entity_names),
    }
    return summary, evidence


def consolidate_episodes(
    connection: sqlite3.Connection,
    agent_id: str,
    *,
    now_ms: int,
    limit: int = 64,
    maximum_per_cluster: int = 2,
    candidate_limit: int = 512,
) -> dict[str, Any]:
    """Persist compact summaries; raw observations and transitions are untouched."""
    initialize_consolidation_schema(connection)
    candidates = load_episode_candidates(connection, agent_id, candidate_limit=candidate_limit)
    batch = select_consolidation_batch(
        candidates, now_ms=now_ms, limit=limit, maximum_per_cluster=maximum_per_cluster
    )
    inserted = 0
    now_text = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    with connection:
        for scored in batch:
            item = scored.candidate
            summary, evidence = _summary_for(scored)
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO episode_consolidation_links(
                    agent_id, run_id, sequence, source_memory_id, cluster_key,
                    score, occurred_at_ms, reward, health_loss, hunger_loss,
                    death_observed, entity_type_ids_json, evidence_json, consolidated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item.agent_id, item.run_id, item.sequence, item.memory_id,
                    item.cluster_key, scored.score, item.occurred_at_ms, item.reward,
                    item.health_loss, item.hunger_loss, int(item.death_observed),
                    json.dumps(list(item.entity_type_ids), separators=(",", ":")),
                    json.dumps(evidence, sort_keys=True, separators=(",", ":"), allow_nan=False),
                    now_text,
                ),
            )
            if cursor.rowcount == 0:
                continue
            existing = connection.execute(
                """
                SELECT episode_count, score_sum, reward_sum, health_loss_sum,
                       hunger_loss_sum, death_count, first_seen_ms, last_seen_ms,
                       entity_support_json, representative_memory_ids_json
                FROM consolidated_memory_clusters
                WHERE agent_id = ? AND cluster_key = ?
                """,
                (agent_id, item.cluster_key),
            ).fetchone()
            if existing is None:
                entity_support = {str(value): 1 for value in item.entity_type_ids}
                examples = [item.memory_id]
                connection.execute(
                    """
                    INSERT INTO consolidated_memory_clusters(
                        agent_id, cluster_key, episode_count, score_sum, reward_sum,
                        health_loss_sum, hunger_loss_sum, death_count, first_seen_ms,
                        last_seen_ms, context_json, entity_support_json,
                        representative_memory_ids_json, evidence_basis,
                        causal_claim_allowed, updated_at
                    ) VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                    """,
                    (
                        agent_id, item.cluster_key, scored.score, item.reward,
                        item.health_loss, item.hunger_loss, int(item.death_observed),
                        item.occurred_at_ms, item.occurred_at_ms,
                        json.dumps(summary["context"], sort_keys=True, separators=(",", ":")),
                        json.dumps(entity_support, sort_keys=True, separators=(",", ":")),
                        json.dumps(examples, separators=(",", ":")),
                        "repeated_observed_context_outcomes_not_causal", now_text,
                    ),
                )
            else:
                entity_support = _json_object(existing["entity_support_json"])
                for value in item.entity_type_ids:
                    key = str(value)
                    entity_support[key] = int(entity_support.get(key, 0)) + 1
                examples = json.loads(existing["representative_memory_ids_json"])
                if len(examples) < 8:
                    examples.append(item.memory_id)
                connection.execute(
                    """
                    UPDATE consolidated_memory_clusters
                    SET episode_count = episode_count + 1,
                        score_sum = score_sum + ?, reward_sum = reward_sum + ?,
                        health_loss_sum = health_loss_sum + ?,
                        hunger_loss_sum = hunger_loss_sum + ?,
                        death_count = death_count + ?,
                        first_seen_ms = MIN(first_seen_ms, ?),
                        last_seen_ms = MAX(last_seen_ms, ?),
                        entity_support_json = ?, representative_memory_ids_json = ?,
                        updated_at = ?
                    WHERE agent_id = ? AND cluster_key = ?
                    """,
                    (
                        scored.score, item.reward, item.health_loss, item.hunger_loss,
                        int(item.death_observed), item.occurred_at_ms, item.occurred_at_ms,
                        json.dumps(entity_support, sort_keys=True, separators=(",", ":")),
                        json.dumps(examples, separators=(",", ":")), now_text,
                        agent_id, item.cluster_key,
                    ),
                )
            inserted += 1

    return {
        "candidate_count": len(candidates),
        "selected_count": len(batch),
        "newly_consolidated": inserted,
        "cluster_count": int(connection.execute(
            "SELECT COUNT(*) FROM consolidated_memory_clusters WHERE agent_id = ?",
            (agent_id,),
        ).fetchone()[0]),
        "raw_records_preserved": True,
        "causal_claims_created": 0,
    }


def retrieve_consolidated_memories(
    connection: sqlite3.Connection,
    agent_id: str,
    observation: dict[str, Any],
    *,
    limit: int = 8,
    candidate_limit: int = MAX_RECALL_CANDIDATES,
) -> list[dict[str, Any]]:
    """Recall similar context clusters using a bounded candidate scan."""
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 64:
        raise ValueError("limit must be an integer from 1 to 64.")
    if (
        isinstance(candidate_limit, bool)
        or not isinstance(candidate_limit, int)
        or not 1 <= candidate_limit <= 10000
    ):
        raise ValueError("candidate_limit must be an integer from 1 to 10000.")
    tables = {
        row["name"] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table'"
        )
    }
    if "consolidated_memory_clusters" not in tables:
        return []
    nearby = observation.get("nearby_entities")
    current_entities = {
        entity["entity_type_id"] for entity in nearby
        if isinstance(nearby, list) and isinstance(entity, dict)
        and isinstance(entity.get("entity_type_id"), int)
        and not isinstance(entity.get("entity_type_id"), bool)
        and entity["entity_type_id"] > 0
    } if isinstance(nearby, list) else set()
    current_entity_names: set[str] = set()
    if isinstance(nearby, list):
        for entity in nearby:
            if not isinstance(entity, dict):
                continue
            for raw_name in (entity.get("name"), entity.get("entity_name")):
                if isinstance(raw_name, str) and raw_name.strip():
                    name = raw_name.strip().casefold()[:96]
                    if name != "unknown":
                        current_entity_names.add(name)
                        break
    rows = connection.execute(
        """
        SELECT cluster_key, episode_count, score_sum, reward_sum, health_loss_sum,
               hunger_loss_sum, death_count, first_seen_ms, last_seen_ms,
               context_json, entity_support_json, representative_memory_ids_json,
               evidence_basis
        FROM consolidated_memory_clusters
        WHERE agent_id = ?
        ORDER BY episode_count DESC, score_sum DESC, last_seen_ms DESC
        LIMIT ?
        """,
        (agent_id, candidate_limit),
    ).fetchall()
    ranked: list[tuple[float, dict[str, Any]]] = []
    for row in rows:
        context = _json_object(row["context_json"])
        prior_entities = {
            value for value in context.get("entity_type_ids", [])
            if isinstance(value, int) and not isinstance(value, bool) and value > 0
        }
        prior_names = {
            name.casefold() for name in context.get("entity_names", [])
            if isinstance(name, str) and name.strip() and name.casefold() != "unknown"
        }
        if current_entity_names and prior_names:
            union = current_entity_names | prior_names
            overlap = len(current_entity_names & prior_names) / len(union) if union else 0.0
            entity_match_basis = "stable_entity_names"
        else:
            union = current_entities | prior_entities
            overlap = len(current_entities & prior_entities) / len(union) if union else 0.0
            entity_match_basis = "legacy_registry_ids"
        environment = observation.get("environment")
        if not isinstance(environment, dict):
            environment = {}
        dimension = observation.get("dimension") or environment.get("dimension")
        biome = observation.get("biome") or environment.get("biome")
        similarity = 0.70 * overlap
        if dimension and dimension == context.get("dimension"):
            similarity += 0.20
        if biome and biome == context.get("biome"):
            similarity += 0.10
        if similarity <= 0.0:
            continue
        count = int(row["episode_count"])
        item = {
            "cluster_key": row["cluster_key"],
            "candidate_scan_capped": len(rows) == candidate_limit,
            "similarity": round(similarity, 5),
            "entity_match_basis": entity_match_basis,
            "episode_count": count,
            "mean_score": round(float(row["score_sum"]) / count, 5),
            "mean_reward": round(float(row["reward_sum"]) / count, 5),
            "mean_health_loss": round(float(row["health_loss_sum"]) / count, 5),
            "mean_hunger_loss": round(float(row["hunger_loss_sum"]) / count, 5),
            "death_fraction": round(float(row["death_count"]) / count, 5),
            "first_seen_ms": int(row["first_seen_ms"]),
            "last_seen_ms": int(row["last_seen_ms"]),
            "context": context,
            "entity_support": _json_object(row["entity_support_json"]),
            "representative_memory_ids": json.loads(row["representative_memory_ids_json"]),
            "evidence_basis": row["evidence_basis"],
            "causal_claim_allowed": False,
        }
        ranked.append((similarity, item))
    ranked.sort(key=lambda entry: (-entry[0], -entry[1]["episode_count"], entry[1]["cluster_key"]))
    return [item for _, item in ranked[:limit]]


def _main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Preview or explicitly apply non-destructive MINEBRAIN episodic consolidation."
    )
    parser.add_argument("--db", type=Path, required=True, help="Existing MINEBRAIN SQLite database.")
    parser.add_argument("--agent-id", required=True)
    parser.add_argument("--limit", type=int, default=64)
    parser.add_argument("--apply", action="store_true", help="Persist summaries; otherwise read-only.")
    args = parser.parse_args(argv)
    if not args.db.is_file():
        parser.error(f"Database does not exist: {args.db}")
    if args.apply:
        connection = sqlite3.connect(args.db, timeout=10.0)
    else:
        connection = sqlite3.connect(args.db.resolve().as_uri() + "?mode=ro", uri=True, timeout=10.0)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        if args.apply:
            result = consolidate_episodes(connection, args.agent_id, now_ms=now_ms, limit=args.limit)
            print("APPLIED: non-destructive episode consolidation")
            print(json.dumps(result, indent=2, sort_keys=True))
        else:
            candidates = load_episode_candidates(connection, args.agent_id)
            batch = select_consolidation_batch(candidates, now_ms=now_ms, limit=args.limit)
            print("READ-ONLY PREVIEW: no database changes made")
            for item in batch:
                candidate = item.candidate
                print(
                    f"memory_id={candidate.memory_id} score={item.score:.4f} "
                    f"reason={candidate.reason_code} cluster={candidate.cluster_key}"
                )
            print(f"Candidates: {len(candidates)} | selected: {len(batch)}")
    finally:
        connection.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
