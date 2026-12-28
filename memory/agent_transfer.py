"""Explicit, provenance-preserving transfer of compact agent memories.

Transfer bundles contain only consolidated summaries, not raw observations,
credentials, checkpoints, or private world saves. Imported knowledge remains in a
separate table with its source-agent identity; it is never mixed into the target
agent's own experience counts.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import hmac
import json
import math
import sqlite3
from typing import Any

TRANSFER_FORMAT_VERSION = 2
MAX_CLUSTERS_PER_BUNDLE = 256
MAX_SEMANTIC_ASSOCIATIONS_PER_BUNDLE = 512
MAX_BUNDLE_BYTES = 1024 * 1024
MAX_TRANSFER_RECALL_CANDIDATES = 2048


def _canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _finite(value: Any, field: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{field} must be numeric.")
    number = float(value)
    if not math.isfinite(number):
        raise ValueError(f"{field} must be finite.")
    return number


def _nonempty(value: Any, field: str, maximum: int = 128) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
        raise ValueError(f"{field} must be a non-empty string of at most {maximum} characters.")
    return value.strip()


def _context(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("cluster context must be an object.")
    allowed = {"dimension", "biome", "block_below", "region_16", "entity_type_ids", "entity_names"}
    if set(value) - allowed:
        raise ValueError("cluster context contains unsupported fields.")
    result: dict[str, Any] = {}
    for key in ("dimension", "biome", "block_below"):
        raw = value.get(key)
        if raw is not None:
            result[key] = _nonempty(raw, f"context.{key}", 96)
        else:
            result[key] = None
    region = value.get("region_16")
    if region is not None:
        if (
            not isinstance(region, list) or len(region) != 2
            or any(isinstance(item, bool) or not isinstance(item, int) for item in region)
        ):
            raise ValueError("context.region_16 must be null or a pair of integers.")
        result["region_16"] = list(region)
    else:
        result["region_16"] = None
    entity_ids = value.get("entity_type_ids", [])
    if (
        not isinstance(entity_ids, list) or len(entity_ids) > 32
        or any(isinstance(item, bool) or not isinstance(item, int) or item <= 0 for item in entity_ids)
        or len(set(entity_ids)) != len(entity_ids)
    ):
        raise ValueError("context.entity_type_ids must contain up to 32 unique positive integers.")
    result["entity_type_ids"] = sorted(entity_ids)
    raw_names = value.get("entity_names", [])
    if (
        not isinstance(raw_names, list) or len(raw_names) > 32
        or any(not isinstance(item, str) or not item.strip() or len(item.strip()) > 96 for item in raw_names)
        or len({item.strip().casefold() for item in raw_names}) != len(raw_names)
    ):
        raise ValueError("context.entity_names must contain up to 32 unique non-empty strings.")
    result["entity_names"] = sorted(
        item.strip().casefold() for item in raw_names
        if item.strip().casefold() != "unknown"
    )
    return result


def initialize_transfer_schema(connection: sqlite3.Connection) -> None:
    """Create isolated imported-memory storage without changing user_version."""
    with connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS transferred_memory_clusters (
                target_agent_id TEXT NOT NULL,
                source_agent_id TEXT NOT NULL,
                source_cluster_key TEXT NOT NULL,
                transfer_hash TEXT NOT NULL,
                episode_count INTEGER NOT NULL CHECK (episode_count > 0),
                mean_score REAL NOT NULL CHECK (mean_score >= 0.0 AND mean_score <= 1.0),
                mean_reward REAL NOT NULL,
                mean_health_loss REAL NOT NULL CHECK (mean_health_loss >= 0.0),
                mean_hunger_loss REAL NOT NULL CHECK (mean_hunger_loss >= 0.0),
                death_fraction REAL NOT NULL CHECK (death_fraction >= 0.0 AND death_fraction <= 1.0),
                context_json TEXT NOT NULL,
                entity_support_json TEXT NOT NULL,
                representative_memory_ids_json TEXT NOT NULL,
                evidence_basis TEXT NOT NULL,
                causal_claim_allowed INTEGER NOT NULL DEFAULT 0 CHECK (causal_claim_allowed = 0),
                imported_at TEXT NOT NULL,
                PRIMARY KEY (target_agent_id, source_agent_id, source_cluster_key),
                FOREIGN KEY (target_agent_id) REFERENCES agents(agent_id)
            );

            CREATE INDEX IF NOT EXISTS idx_transferred_memory_target
                ON transferred_memory_clusters(target_agent_id, source_agent_id, episode_count DESC);

            CREATE TABLE IF NOT EXISTS transferred_semantic_associations (
                target_agent_id TEXT NOT NULL,
                source_agent_id TEXT NOT NULL,
                concept_a TEXT NOT NULL,
                concept_b TEXT NOT NULL,
                transfer_hash TEXT NOT NULL,
                support_count INTEGER NOT NULL CHECK (support_count > 0),
                distinct_run_count INTEGER NOT NULL CHECK (distinct_run_count > 0),
                distinct_context_count INTEGER NOT NULL CHECK (distinct_context_count > 0),
                evidence_label TEXT NOT NULL,
                causal_claim_allowed INTEGER NOT NULL DEFAULT 0
                    CHECK (causal_claim_allowed = 0),
                imported_at TEXT NOT NULL,
                PRIMARY KEY (target_agent_id, source_agent_id, concept_a, concept_b),
                CHECK (concept_a < concept_b),
                FOREIGN KEY (target_agent_id) REFERENCES agents(agent_id)
            );

            CREATE INDEX IF NOT EXISTS idx_transferred_semantic_target
                ON transferred_semantic_associations(target_agent_id, source_agent_id, support_count DESC);
            """
        )


def export_memory_bundle(
    connection: sqlite3.Connection,
    source_agent_id: str,
    *,
    minimum_support: int = 2,
    limit: int = 128,
) -> dict[str, Any]:
    """Export compact cluster summaries with explicit source provenance."""
    source_agent_id = _nonempty(source_agent_id, "source_agent_id")
    if isinstance(minimum_support, bool) or not isinstance(minimum_support, int) or minimum_support < 1:
        raise ValueError("minimum_support must be a positive integer.")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_CLUSTERS_PER_BUNDLE:
        raise ValueError(f"limit must be from 1 to {MAX_CLUSTERS_PER_BUNDLE}.")
    tables = {
        row["name"] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    if "consolidated_memory_clusters" not in tables:
        raise RuntimeError("No consolidated-memory clusters exist; consolidate episodes first.")

    rows = connection.execute(
        """
        SELECT cluster_key, episode_count, score_sum, reward_sum,
               health_loss_sum, hunger_loss_sum, death_count, context_json,
               entity_support_json, representative_memory_ids_json, evidence_basis,
               causal_claim_allowed
        FROM consolidated_memory_clusters
        WHERE agent_id = ? AND episode_count >= ?
        ORDER BY episode_count DESC, score_sum DESC, last_seen_ms DESC
        LIMIT ?
        """,
        (source_agent_id, minimum_support, limit),
    ).fetchall()

    clusters: list[dict[str, Any]] = []
    for row in rows:
        count = int(row["episode_count"])
        if count < minimum_support:
            continue
        if int(row["causal_claim_allowed"]) != 0:
            raise ValueError("Refusing to export a cluster that allows causal claims.")
        context = _context(json.loads(row["context_json"]))
        support = json.loads(row["entity_support_json"])
        if not isinstance(support, dict):
            raise ValueError("stored entity_support_json is not an object.")
        clean_support: dict[str, int] = {}
        for key, value in support.items():
            if not isinstance(key, str) or not key.isdigit():
                raise ValueError("stored entity support contains an invalid key.")
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= count:
                raise ValueError("stored entity support count is invalid.")
            clean_support[key] = value
        examples = json.loads(row["representative_memory_ids_json"])
        if (
            not isinstance(examples, list) or len(examples) > 8
            or any(isinstance(item, bool) or not isinstance(item, int) or item <= 0 for item in examples)
        ):
            raise ValueError("stored representative episode IDs are invalid.")
        clusters.append({
            "cluster_key": _nonempty(row["cluster_key"], "cluster_key", 64),
            "episode_count": count,
            "mean_score": _finite(row["score_sum"], "score_sum") / count,
            "mean_reward": _finite(row["reward_sum"], "reward_sum") / count,
            "mean_health_loss": _finite(row["health_loss_sum"], "health_loss_sum") / count,
            "mean_hunger_loss": _finite(row["hunger_loss_sum"], "hunger_loss_sum") / count,
            "death_fraction": _finite(row["death_count"], "death_count") / count,
            "context": context,
            "entity_support": clean_support,
            "representative_memory_ids": examples,
            "evidence_basis": _nonempty(row["evidence_basis"], "evidence_basis", 160),
            "causal_claim_allowed": False,
        })

    semantic_associations: list[dict[str, Any]] = []
    if "semantic_associations" in tables:
        semantic_rows = connection.execute(
            """
            SELECT concept_a, concept_b, support_count, distinct_run_count,
                   distinct_context_count, evidence_label, causal_claim_allowed
            FROM semantic_associations
            WHERE agent_id = ? AND support_count >= ?
            ORDER BY support_count DESC, distinct_run_count DESC,
                     distinct_context_count DESC, concept_a, concept_b
            LIMIT ?
            """,
            (
                source_agent_id,
                minimum_support,
                MAX_SEMANTIC_ASSOCIATIONS_PER_BUNDLE,
            ),
        ).fetchall()
        for row in semantic_rows:
            concept_a = _nonempty(row["concept_a"], "concept_a", 128)
            concept_b = _nonempty(row["concept_b"], "concept_b", 128)
            if concept_a >= concept_b:
                raise ValueError("semantic association concepts are not canonically ordered.")
            support_count = int(row["support_count"])
            run_count = int(row["distinct_run_count"])
            context_count = int(row["distinct_context_count"])
            if (
                support_count < minimum_support
                or run_count < 1
                or context_count < 1
                or run_count > support_count
                or context_count > support_count
            ):
                raise ValueError("stored semantic association support is invalid.")
            if int(row["causal_claim_allowed"]) != 0:
                raise ValueError("Refusing to export a causal semantic association.")
            evidence_label = (
                "repeated_observed_association"
                if (
                    support_count >= 5
                    and run_count >= 3
                    and context_count >= 2
                )
                else "co_occurrence_only"
            )
            semantic_associations.append({
                "concept_a": concept_a,
                "concept_b": concept_b,
                "support_count": support_count,
                "distinct_run_count": run_count,
                "distinct_context_count": context_count,
                "evidence_label": evidence_label,
                "causal_claim_allowed": False,
            })

    bundle: dict[str, Any] = {
        "format_version": TRANSFER_FORMAT_VERSION,
        "source_agent_id": source_agent_id,
        "exported_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "clusters": clusters,
        "semantic_associations": semantic_associations,
    }
    bundle["bundle_sha256"] = hashlib.sha256(_canonical(bundle).encode("utf-8")).hexdigest()
    if len(_canonical(bundle).encode("utf-8")) > MAX_BUNDLE_BYTES:
        raise ValueError("Transfer bundle exceeds the 1 MiB size limit.")
    return bundle


def _validate_bundle(bundle: Any) -> tuple[str, str, list[dict[str, Any]], list[dict[str, Any]]]:
    if not isinstance(bundle, dict):
        raise ValueError("transfer bundle must be an object.")
    bundle_version = bundle.get("format_version")
    if (
        isinstance(bundle_version, bool)
        or not isinstance(bundle_version, int)
        or bundle_version not in (1, TRANSFER_FORMAT_VERSION)
    ):
        raise ValueError("unsupported transfer bundle version.")
    source_agent_id = _nonempty(bundle.get("source_agent_id"), "source_agent_id")
    exported_at = _nonempty(bundle.get("exported_at"), "exported_at", 64)
    clusters = bundle.get("clusters")
    if not isinstance(clusters, list) or len(clusters) > MAX_CLUSTERS_PER_BUNDLE:
        raise ValueError("clusters must be a list within the bundle limit.")
    if len(_canonical(bundle).encode("utf-8")) > MAX_BUNDLE_BYTES:
        raise ValueError("Transfer bundle exceeds the 1 MiB size limit.")
    expected_hash = bundle.get("bundle_sha256")
    if not isinstance(expected_hash, str) or len(expected_hash) != 64:
        raise ValueError("bundle_sha256 is missing or invalid.")
    unsigned = {key: value for key, value in bundle.items() if key != "bundle_sha256"}
    actual_hash = hashlib.sha256(_canonical(unsigned).encode("utf-8")).hexdigest()
    if not hmac.compare_digest(expected_hash, actual_hash):
        raise ValueError("transfer bundle integrity check failed.")
    clean_clusters: list[dict[str, Any]] = []
    seen_keys: set[str] = set()
    for raw in clusters:
        if not isinstance(raw, dict):
            raise ValueError("each transferred cluster must be an object.")
        raw_context = raw.get("context")
        if (
            bundle_version == 1
            and isinstance(raw_context, dict)
            and "entity_names" in raw_context
        ):
            raise ValueError("version 1 transfer contexts cannot contain entity_names.")
        key = _nonempty(raw.get("cluster_key"), "cluster_key", 64)
        if key in seen_keys:
            raise ValueError("duplicate cluster_key in transfer bundle.")
        seen_keys.add(key)
        count = raw.get("episode_count")
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise ValueError("episode_count must be a positive integer.")
        mean_score = _finite(raw.get("mean_score"), "mean_score")
        mean_reward = _finite(raw.get("mean_reward"), "mean_reward")
        health_loss = _finite(raw.get("mean_health_loss"), "mean_health_loss")
        hunger_loss = _finite(raw.get("mean_hunger_loss"), "mean_hunger_loss")
        death_fraction = _finite(raw.get("death_fraction"), "death_fraction")
        if not 0.0 <= mean_score <= 1.0 or health_loss < 0 or hunger_loss < 0 or not 0.0 <= death_fraction <= 1.0:
            raise ValueError("cluster metrics are outside allowed ranges.")
        context = _context(raw.get("context"))
        support = raw.get("entity_support")
        if not isinstance(support, dict):
            raise ValueError("entity_support must be an object.")
        clean_support: dict[str, int] = {}
        for entity_id, value in support.items():
            if not isinstance(entity_id, str) or not entity_id.isdigit() or int(entity_id) <= 0:
                raise ValueError("entity_support contains an invalid entity identifier.")
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= count:
                raise ValueError("entity_support contains an invalid count.")
            clean_support[entity_id] = value
        examples = raw.get("representative_memory_ids")
        if (
            not isinstance(examples, list) or len(examples) > 8
            or any(isinstance(item, bool) or not isinstance(item, int) or item <= 0 for item in examples)
        ):
            raise ValueError("representative_memory_ids is invalid.")
        evidence_basis = _nonempty(raw.get("evidence_basis"), "evidence_basis", 160)
        if raw.get("causal_claim_allowed") is not False:
            raise ValueError("causal claims are prohibited in transferred memories.")
        clean_clusters.append({
            "cluster_key": key,
            "episode_count": count,
            "mean_score": mean_score,
            "mean_reward": mean_reward,
            "mean_health_loss": health_loss,
            "mean_hunger_loss": hunger_loss,
            "death_fraction": death_fraction,
            "context": context,
            "entity_support": clean_support,
            "representative_memory_ids": examples,
            "evidence_basis": evidence_basis,
        })

    raw_semantic = bundle.get("semantic_associations", [])
    if (
        not isinstance(raw_semantic, list)
        or len(raw_semantic) > MAX_SEMANTIC_ASSOCIATIONS_PER_BUNDLE
    ):
        raise ValueError("semantic_associations must be a list within the bundle limit.")
    clean_semantic: list[dict[str, Any]] = []
    seen_semantic: set[tuple[str, str]] = set()
    for raw in raw_semantic:
        if not isinstance(raw, dict):
            raise ValueError("each semantic association must be an object.")
        concept_a = _nonempty(raw.get("concept_a"), "concept_a", 128)
        concept_b = _nonempty(raw.get("concept_b"), "concept_b", 128)
        if concept_a >= concept_b:
            raise ValueError("semantic concepts must be in canonical sorted order.")
        pair = (concept_a, concept_b)
        if pair in seen_semantic:
            raise ValueError("duplicate semantic association in transfer bundle.")
        seen_semantic.add(pair)
        support = raw.get("support_count")
        run_count = raw.get("distinct_run_count")
        context_count = raw.get("distinct_context_count")
        for name, value in (
            ("support_count", support),
            ("distinct_run_count", run_count),
            ("distinct_context_count", context_count),
        ):
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError(f"{name} must be a positive integer.")
        if run_count > support or context_count > support:
            raise ValueError("semantic association support counts are inconsistent.")
        label = raw.get("evidence_label")
        if label not in ("co_occurrence_only", "repeated_observed_association"):
            raise ValueError("unsupported semantic evidence label.")
        qualifies = support >= 5 and run_count >= 3 and context_count >= 2
        if label == "repeated_observed_association" and not qualifies:
            raise ValueError("semantic association label overstates its evidence.")
        if raw.get("causal_claim_allowed") is not False:
            raise ValueError("causal claims are prohibited in transferred semantic associations.")
        clean_semantic.append({
            "concept_a": concept_a,
            "concept_b": concept_b,
            "support_count": support,
            "distinct_run_count": run_count,
            "distinct_context_count": context_count,
            "evidence_label": (
                "repeated_observed_association" if qualifies else "co_occurrence_only"
            ),
        })
    return source_agent_id, expected_hash, clean_clusters, clean_semantic


def import_memory_bundle(
    connection: sqlite3.Connection,
    target_agent_id: str,
    bundle: Any,
) -> dict[str, int]:
    """Import a validated bundle into a provenance-separated table."""
    target_agent_id = _nonempty(target_agent_id, "target_agent_id")
    source_agent_id, transfer_hash, clusters, semantic_associations = _validate_bundle(bundle)
    if target_agent_id == source_agent_id:
        raise ValueError("an agent cannot import its own memory bundle.")
    initialize_transfer_schema(connection)
    imported = 0
    skipped = 0
    now_text = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
    with connection:
        for cluster in clusters:
            cursor = connection.execute(
                """
                INSERT INTO transferred_memory_clusters(
                    target_agent_id, source_agent_id, source_cluster_key,
                    transfer_hash, episode_count, mean_score, mean_reward,
                    mean_health_loss, mean_hunger_loss, death_fraction,
                    context_json, entity_support_json, representative_memory_ids_json,
                    evidence_basis, causal_claim_allowed, imported_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                ON CONFLICT(target_agent_id, source_agent_id, source_cluster_key)
                DO UPDATE SET
                    transfer_hash = excluded.transfer_hash,
                    episode_count = excluded.episode_count,
                    mean_score = excluded.mean_score,
                    mean_reward = excluded.mean_reward,
                    mean_health_loss = excluded.mean_health_loss,
                    mean_hunger_loss = excluded.mean_hunger_loss,
                    death_fraction = excluded.death_fraction,
                    context_json = excluded.context_json,
                    entity_support_json = excluded.entity_support_json,
                    representative_memory_ids_json = excluded.representative_memory_ids_json,
                    evidence_basis = excluded.evidence_basis,
                    imported_at = excluded.imported_at
                WHERE excluded.transfer_hash != transferred_memory_clusters.transfer_hash
                  AND excluded.episode_count >= transferred_memory_clusters.episode_count
                """,
                (
                    target_agent_id, source_agent_id, cluster["cluster_key"],
                    transfer_hash, cluster["episode_count"], cluster["mean_score"],
                    cluster["mean_reward"], cluster["mean_health_loss"],
                    cluster["mean_hunger_loss"], cluster["death_fraction"],
                    _canonical(cluster["context"]), _canonical(cluster["entity_support"]),
                    _canonical(cluster["representative_memory_ids"]),
                    cluster["evidence_basis"], now_text,
                ),
            )
            if cursor.rowcount:
                imported += 1
            else:
                skipped += 1

        semantic_imported = 0
        semantic_skipped = 0
        for association in semantic_associations:
            cursor = connection.execute(
                """
                INSERT INTO transferred_semantic_associations(
                    target_agent_id, source_agent_id, concept_a, concept_b,
                    transfer_hash, support_count, distinct_run_count,
                    distinct_context_count, evidence_label,
                    causal_claim_allowed, imported_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                ON CONFLICT(target_agent_id, source_agent_id, concept_a, concept_b)
                DO UPDATE SET
                    transfer_hash = excluded.transfer_hash,
                    support_count = excluded.support_count,
                    distinct_run_count = excluded.distinct_run_count,
                    distinct_context_count = excluded.distinct_context_count,
                    evidence_label = excluded.evidence_label,
                    causal_claim_allowed = 0,
                    imported_at = excluded.imported_at
                WHERE excluded.transfer_hash != transferred_semantic_associations.transfer_hash
                  AND excluded.support_count >= transferred_semantic_associations.support_count
                """,
                (
                    target_agent_id, source_agent_id, association["concept_a"],
                    association["concept_b"], transfer_hash,
                    association["support_count"], association["distinct_run_count"],
                    association["distinct_context_count"], association["evidence_label"],
                    now_text,
                ),
            )
            if cursor.rowcount:
                semantic_imported += 1
            else:
                semantic_skipped += 1
    return {
        "clusters_received": len(clusters),
        "clusters_imported": imported,
        "clusters_skipped": skipped,
        "semantic_associations_received": len(semantic_associations),
        "semantic_associations_imported": semantic_imported,
        "semantic_associations_skipped": semantic_skipped,
    }


def retrieve_transferred_semantic_associations(
    connection: sqlite3.Connection,
    target_agent_id: str,
    observation: dict[str, Any],
    *,
    minimum_support: int = 1,
    limit: int = 64,
) -> list[dict[str, Any]]:
    """Retrieve shared concept associations without merging them into local memory."""
    target_agent_id = _nonempty(target_agent_id, "target_agent_id")
    if isinstance(minimum_support, bool) or not isinstance(minimum_support, int) or minimum_support < 1:
        raise ValueError("minimum_support must be a positive integer.")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 256:
        raise ValueError("limit must be an integer from 1 to 256.")
    from memory.semantic import extract_concept_nodes

    nodes = extract_concept_nodes(observation)
    if not nodes:
        return []
    tables = {
        row["name"] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    if "transferred_semantic_associations" not in tables:
        return []
    placeholders = ",".join("?" for _ in nodes)
    rows = connection.execute(
        f"""
        SELECT source_agent_id, concept_a, concept_b, support_count,
               distinct_run_count, distinct_context_count, evidence_label
        FROM transferred_semantic_associations
        WHERE target_agent_id = ? AND support_count >= ?
          AND (concept_a IN ({placeholders}) OR concept_b IN ({placeholders}))
        ORDER BY support_count DESC, distinct_run_count DESC,
                 distinct_context_count DESC, source_agent_id, concept_a, concept_b
        LIMIT ?
        """,
        (target_agent_id, minimum_support, *nodes, *nodes, limit),
    ).fetchall()
    present = set(nodes)
    results: list[dict[str, Any]] = []
    for row in rows:
        concept_a = str(row["concept_a"])
        concept_b = str(row["concept_b"])
        results.append({
            "source_agent_id": str(row["source_agent_id"]),
            "concept_a": concept_a,
            "concept_b": concept_b,
            "matched_concepts": sorted({concept_a, concept_b} & present),
            "related_concepts": sorted({concept_a, concept_b} - present),
            "support_count": int(row["support_count"]),
            "distinct_run_count": int(row["distinct_run_count"]),
            "distinct_context_count": int(row["distinct_context_count"]),
            "evidence_label": str(row["evidence_label"]),
            "memory_origin": "transferred_semantic_association",
            "evidence_basis": "source_agent_salient_episode_co_occurrence",
            "causal_claim_allowed": False,
        })
    return results


def retrieve_transferred_memories(
    connection: sqlite3.Connection,
    target_agent_id: str,
    observation: dict[str, Any],
    *,
    limit: int = 8,
    candidate_limit: int = MAX_TRANSFER_RECALL_CANDIDATES,
) -> list[dict[str, Any]]:
    """Retrieve shared clusters with a bounded scan and source provenance."""
    target_agent_id = _nonempty(target_agent_id, "target_agent_id")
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
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    if "transferred_memory_clusters" not in tables:
        return []
    nearby = observation.get("nearby_entities")
    current_entities = set()
    current_entity_names = set()
    if isinstance(nearby, list):
        for entity in nearby:
            if isinstance(entity, dict):
                value = entity.get("entity_type_id")
                if isinstance(value, int) and not isinstance(value, bool) and value > 0:
                    current_entities.add(value)
                for raw_name in (entity.get("name"), entity.get("entity_name")):
                    if isinstance(raw_name, str) and raw_name.strip():
                        name = raw_name.strip().casefold()[:96]
                        if name != "unknown":
                            current_entity_names.add(name)
                            break
    rows = connection.execute(
        """
        SELECT source_agent_id, source_cluster_key, episode_count, mean_score,
               mean_reward, mean_health_loss, mean_hunger_loss, death_fraction,
               context_json, entity_support_json, evidence_basis
        FROM transferred_memory_clusters
        WHERE target_agent_id = ?
        ORDER BY episode_count DESC, imported_at DESC
        LIMIT ?
        """,
        (target_agent_id, candidate_limit),
    ).fetchall()
    ranked: list[tuple[float, dict[str, Any]]] = []
    for row in rows:
        context = json.loads(row["context_json"])
        prior_entities = set(context.get("entity_type_ids", []))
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
        ranked.append((similarity, {
            "source_agent_id": row["source_agent_id"],
            "source_cluster_key": row["source_cluster_key"],
            "candidate_scan_capped": len(rows) == candidate_limit,
            "similarity": round(similarity, 5),
            "entity_match_basis": entity_match_basis,
            "episode_count": int(row["episode_count"]),
            "mean_score": float(row["mean_score"]),
            "mean_reward": float(row["mean_reward"]),
            "mean_health_loss": float(row["mean_health_loss"]),
            "mean_hunger_loss": float(row["mean_hunger_loss"]),
            "death_fraction": float(row["death_fraction"]),
            "context": context,
            "entity_support": json.loads(row["entity_support_json"]),
            "evidence_basis": row["evidence_basis"],
            "memory_origin": "transferred_observational_summary",
            "causal_claim_allowed": False,
        }))
    ranked.sort(key=lambda item: (-item[0], -item[1]["episode_count"], item[1]["source_agent_id"]))
    return [item for _, item in ranked[:limit]]
