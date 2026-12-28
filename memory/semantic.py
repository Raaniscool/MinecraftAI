"""Evidence-qualified semantic co-occurrence memory.

The miner builds concept-to-concept associations from salient episode observations.
It does not infer causation, assign threat labels, or select actions. Associations
remain traceable to source episodes and are only called repeated associations when
they have support across multiple episodes, runs, and contexts.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import itertools
import json
import re
import sqlite3
from typing import Any
import zlib

SEMANTIC_MEMORY_VERSION = 1
MAX_EPISODES_PER_PASS = 2048
MAX_CONCEPTS_PER_EPISODE = 24
MAX_PAIRS_PER_EPISODE = 256
MAX_PAYLOAD_BYTES = 8 * 1024 * 1024
PROMOTION_MINIMUM_SUPPORT = 5
PROMOTION_MINIMUM_RUNS = 3
PROMOTION_MINIMUM_CONTEXTS = 2


def _clean_identifier(value: Any, maximum: int = 96) -> str | None:
    if not isinstance(value, str):
        return None
    normalized = value.strip().lower()
    if not normalized:
        return None
    normalized = re.sub(r"[^a-z0-9_.:-]+", "_", normalized)
    normalized = normalized.strip("_:.")
    return normalized[:maximum] if normalized else None


def _add_node(nodes: list[str], kind: str, value: Any) -> None:
    clean = _clean_identifier(value)
    if clean is None:
        return
    node = f"{kind}:{clean}"
    if node not in nodes and len(nodes) < MAX_CONCEPTS_PER_EPISODE:
        nodes.append(node)


def extract_concept_nodes(observation: dict[str, Any]) -> tuple[str, ...]:
    """Extract a small stable set of observed concept identifiers."""
    if not isinstance(observation, dict):
        raise ValueError("observation must be an object.")
    nodes: list[str] = []
    environment = observation.get("environment")
    if not isinstance(environment, dict):
        environment = {}

    _add_node(nodes, "dimension", observation.get("dimension") or environment.get("dimension"))
    _add_node(nodes, "biome", observation.get("biome") or environment.get("biome"))
    _add_node(nodes, "block", observation.get("block_below") or environment.get("block_below"))

    nearby = observation.get("nearby_entities")
    if isinstance(nearby, list):
        ordered_entities = sorted(
            (
                item for item in nearby
                if isinstance(item, dict)
                and item.get("type") != "player"
                and item.get("type") != "item"
                and item.get("name") != "item"
                and not item.get("username")
            ),
            key=lambda item: (
                float(item.get("distance", 999999))
                if isinstance(item.get("distance"), (int, float))
                and not isinstance(item.get("distance"), bool)
                else 999999,
                str(item.get("name", "")),
            ),
        )
        for entity in ordered_entities:
            # Names are more portable than numeric registry IDs across servers.
            name = entity.get("name")
            if not isinstance(name, str) or not name.strip():
                registry_id = entity.get("entity_type_id")
                if isinstance(registry_id, int) and not isinstance(registry_id, bool) and registry_id > 0:
                    name = f"registry_{registry_id}"
            _add_node(nodes, "entity", name)
            if len(nodes) >= MAX_CONCEPTS_PER_EPISODE:
                break

    inventory = observation.get("inventory")
    if isinstance(inventory, dict):
        slots = inventory.get("slots")
        if isinstance(slots, list):
            seen_items: set[str] = set()
            for entry in slots:
                if not isinstance(entry, dict):
                    continue
                item = entry.get("item")
                if not isinstance(item, dict):
                    continue
                count = item.get("count")
                if isinstance(count, (int, float)) and not isinstance(count, bool) and count <= 0:
                    continue
                name = item.get("name")
                normalized = _clean_identifier(name)
                if normalized is None or normalized in seen_items:
                    continue
                seen_items.add(normalized)
                _add_node(nodes, "item", normalized)
                if len(nodes) >= MAX_CONCEPTS_PER_EPISODE:
                    break

    interaction = observation.get("interaction")
    if isinstance(interaction, dict):
        candidates = interaction.get("candidates")
        if isinstance(candidates, list):
            for candidate in candidates:
                if isinstance(candidate, dict):
                    _add_node(nodes, "block", candidate.get("block_name"))
                    if len(nodes) >= MAX_CONCEPTS_PER_EPISODE:
                        break

    block_autonomy = observation.get("block_autonomy")
    if isinstance(block_autonomy, dict):
        candidates = block_autonomy.get("candidates")
        if isinstance(candidates, list):
            for candidate in candidates:
                if isinstance(candidate, dict):
                    _add_node(nodes, "block", candidate.get("block_name"))
                    if len(nodes) >= MAX_CONCEPTS_PER_EPISODE:
                        break

    crafting = observation.get("crafting")
    if isinstance(crafting, dict):
        candidates = crafting.get("candidates")
        if isinstance(candidates, list):
            for candidate in candidates:
                if isinstance(candidate, dict):
                    _add_node(nodes, "item", candidate.get("output"))
                    if len(nodes) >= MAX_CONCEPTS_PER_EPISODE:
                        break

    curiosity = observation.get("curiosity")
    if isinstance(curiosity, dict):
        for field, kind in (
            ("visible_block_types", "block"),
            ("new_block_types", "block"),
            ("new_entity_types", "entity"),
            ("new_item_types", "item"),
        ):
            values = curiosity.get(field)
            if not isinstance(values, list):
                continue
            for value in values:
                _add_node(nodes, kind, value)
                if len(nodes) >= MAX_CONCEPTS_PER_EPISODE:
                    break

    return tuple(nodes)


def _decode_payload(row: sqlite3.Row) -> dict[str, Any]:
    payload_json = row["payload_json"]
    codec = row["payload_codec"] if "payload_codec" in row.keys() else None
    compressed = row["payload_zlib"] if "payload_zlib" in row.keys() else None
    if codec in (None, "", "none"):
        raw = payload_json
    elif codec == "zlib-json-v1":
        if not isinstance(compressed, (bytes, bytearray, memoryview)):
            raise ValueError("compressed semantic observation has no payload bytes.")
        decoder = zlib.decompressobj()
        decoded = decoder.decompress(bytes(compressed), MAX_PAYLOAD_BYTES + 1)
        if len(decoded) > MAX_PAYLOAD_BYTES or decoder.unconsumed_tail:
            raise ValueError("decompressed semantic observation exceeds the 8 MiB limit.")
        decoded += decoder.flush()
        if len(decoded) > MAX_PAYLOAD_BYTES:
            raise ValueError("decompressed semantic observation exceeds the 8 MiB limit.")
        raw = decoded.decode("utf-8")
    else:
        raise ValueError(f"unsupported semantic observation codec: {codec!r}")
    decoded_payload = json.loads(raw)
    if not isinstance(decoded_payload, dict):
        raise ValueError("semantic observation payload must be a JSON object.")
    return decoded_payload


def _context_key(observation: dict[str, Any]) -> str:
    environment = observation.get("environment")
    if not isinstance(environment, dict):
        environment = {}
    context = {
        "dimension": _clean_identifier(
            observation.get("dimension") or environment.get("dimension")
        ),
        "biome": _clean_identifier(
            observation.get("biome") or environment.get("biome")
        ),
        "block_below": _clean_identifier(
            observation.get("block_below") or environment.get("block_below")
        ),
    }
    encoded = json.dumps(context, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()[:24]


def initialize_semantic_memory_schema(connection: sqlite3.Connection) -> None:
    """Create separate semantic pair and source-episode tables additively."""
    with connection:
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS semantic_episode_pairs (
                agent_id TEXT NOT NULL,
                memory_id INTEGER NOT NULL,
                run_id TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                concept_a TEXT NOT NULL,
                concept_b TEXT NOT NULL,
                context_key TEXT NOT NULL,
                occurred_at_ms INTEGER NOT NULL,
                PRIMARY KEY (agent_id, memory_id, concept_a, concept_b),
                CHECK (concept_a < concept_b),
                FOREIGN KEY (agent_id) REFERENCES agents(agent_id),
                FOREIGN KEY (memory_id) REFERENCES important_episodes(memory_id)
            );

            CREATE INDEX IF NOT EXISTS idx_semantic_episode_pair_a
                ON semantic_episode_pairs(agent_id, concept_a, concept_b);
            CREATE INDEX IF NOT EXISTS idx_semantic_episode_pair_b
                ON semantic_episode_pairs(agent_id, concept_b, concept_a);
            CREATE INDEX IF NOT EXISTS idx_semantic_episode_pair_run
                ON semantic_episode_pairs(agent_id, run_id, context_key);

            CREATE TABLE IF NOT EXISTS semantic_episode_scans (
                agent_id TEXT NOT NULL,
                memory_id INTEGER NOT NULL,
                run_id TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                concept_count INTEGER NOT NULL CHECK (concept_count >= 0),
                pair_count INTEGER NOT NULL CHECK (pair_count >= 0),
                processed_at TEXT NOT NULL,
                PRIMARY KEY (agent_id, memory_id),
                FOREIGN KEY (agent_id) REFERENCES agents(agent_id),
                FOREIGN KEY (memory_id) REFERENCES important_episodes(memory_id)
            );
            CREATE INDEX IF NOT EXISTS idx_semantic_episode_scans_agent
                ON semantic_episode_scans(agent_id, memory_id);

            CREATE TABLE IF NOT EXISTS semantic_associations (
                agent_id TEXT NOT NULL,
                concept_a TEXT NOT NULL,
                concept_b TEXT NOT NULL,
                support_count INTEGER NOT NULL CHECK (support_count > 0),
                distinct_run_count INTEGER NOT NULL CHECK (distinct_run_count > 0),
                distinct_context_count INTEGER NOT NULL CHECK (distinct_context_count > 0),
                first_seen_ms INTEGER NOT NULL,
                last_seen_ms INTEGER NOT NULL,
                evidence_label TEXT NOT NULL,
                causal_claim_allowed INTEGER NOT NULL DEFAULT 0
                    CHECK (causal_claim_allowed = 0),
                updated_at TEXT NOT NULL,
                PRIMARY KEY (agent_id, concept_a, concept_b),
                CHECK (concept_a < concept_b),
                FOREIGN KEY (agent_id) REFERENCES agents(agent_id)
            );
            """
        )
        # Backfill scan markers for episodes already represented by pair links
        # before this incremental cursor existed.
        now_text = datetime.now(timezone.utc).isoformat(timespec="milliseconds")
        with connection:
            connection.execute(
                """
                INSERT OR IGNORE INTO semantic_episode_scans(
                    agent_id, memory_id, run_id, sequence,
                    concept_count, pair_count, processed_at
                )
                SELECT agent_id, memory_id, MIN(run_id), MIN(sequence),
                       0, COUNT(*), ?
                FROM semantic_episode_pairs
                GROUP BY agent_id, memory_id
                """,
                (now_text,),
            )


def preview_semantic_associations(
    connection: sqlite3.Connection,
    agent_id: str,
    *,
    episode_limit: int = MAX_EPISODES_PER_PASS,
    pair_limit: int = 64,
) -> dict[str, Any]:
    """Read-only preview of semantic pair support without creating tables."""
    if not isinstance(agent_id, str) or not agent_id.strip():
        raise ValueError("agent_id must be a non-empty string.")
    if (
        isinstance(episode_limit, bool)
        or not isinstance(episode_limit, int)
        or not 1 <= episode_limit <= 10000
    ):
        raise ValueError("episode_limit must be an integer from 1 to 10000.")
    if (
        isinstance(pair_limit, bool)
        or not isinstance(pair_limit, int)
        or not 1 <= pair_limit <= 256
    ):
        raise ValueError("pair_limit must be an integer from 1 to 256.")

    tables = {
        row["name"] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    if not {"important_episodes", "records"}.issubset(tables):
        raise RuntimeError("Database is missing important_episodes or records.")

    record_columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(records)")
    }
    compressed = "r.payload_zlib" if "payload_zlib" in record_columns else "NULL AS payload_zlib"
    codec = "r.payload_codec" if "payload_codec" in record_columns else "NULL AS payload_codec"
    pending_filter = ""
    if "semantic_episode_scans" in tables:
        pending_filter = """
          AND NOT EXISTS (
              SELECT 1 FROM semantic_episode_scans AS scan
              WHERE scan.agent_id = episode.agent_id
                AND scan.memory_id = episode.memory_id
          )
        """
    rows = connection.execute(
        f"""
        SELECT episode.memory_id, episode.run_id, episode.sequence,
               r.sent_at_ms, r.payload_json, {compressed}, {codec}
        FROM important_episodes AS episode
        JOIN records AS r
          ON r.agent_id = episode.agent_id
         AND r.run_id = episode.run_id
         AND r.sequence = episode.sequence
         AND r.message_type = 'observation'
        WHERE episode.agent_id = ?
        {pending_filter}
        ORDER BY episode.memory_id
        LIMIT ?
        """,
        (agent_id, episode_limit),
    ).fetchall()

    evidence: dict[tuple[str, str], dict[str, Any]] = {}
    episodes_with_concepts = 0
    total_pairs = 0
    for row in rows:
        payload = _decode_payload(row)
        nodes = extract_concept_nodes(payload)
        pairs = list(itertools.combinations(sorted(nodes), 2))[:MAX_PAIRS_PER_EPISODE]
        if not pairs:
            continue
        episodes_with_concepts += 1
        context_key = _context_key(payload)
        for concept_a, concept_b in pairs:
            total_pairs += 1
            key = (concept_a, concept_b)
            item = evidence.setdefault(
                key,
                {
                    "concept_a": concept_a,
                    "concept_b": concept_b,
                    "support_count": 0,
                    "runs": set(),
                    "contexts": set(),
                },
            )
            item["support_count"] += 1
            item["runs"].add(str(row["run_id"]))
            item["contexts"].add(context_key)

    ranked = sorted(
        evidence.values(),
        key=lambda item: (
            -item["support_count"],
            -len(item["runs"]),
            -len(item["contexts"]),
            item["concept_a"],
            item["concept_b"],
        ),
    )
    preview = []
    for item in ranked[:pair_limit]:
        support = int(item["support_count"])
        runs = len(item["runs"])
        contexts = len(item["contexts"])
        qualifies = (
            support >= PROMOTION_MINIMUM_SUPPORT
            and runs >= PROMOTION_MINIMUM_RUNS
            and contexts >= PROMOTION_MINIMUM_CONTEXTS
        )
        preview.append({
            "concept_a": item["concept_a"],
            "concept_b": item["concept_b"],
            "support_count": support,
            "distinct_run_count": runs,
            "distinct_context_count": contexts,
            "evidence_label": (
                "repeated_observed_association" if qualifies else "co_occurrence_only"
            ),
            "causal_claim_allowed": False,
        })

    return {
        "episodes_scanned": len(rows),
        "episodes_with_concepts": episodes_with_concepts,
        "unique_pairs": len(evidence),
        "episode_pair_observations": total_pairs,
        "top_associations": preview,
        "read_only": True,
        "causal_claims_created": 0,
    }


def mine_semantic_associations(
    connection: sqlite3.Connection,
    agent_id: str,
    *,
    episode_limit: int = MAX_EPISODES_PER_PASS,
) -> dict[str, int | bool]:
    """Mine episode-level concept co-occurrence links idempotently."""
    if not isinstance(agent_id, str) or not agent_id.strip():
        raise ValueError("agent_id must be a non-empty string.")
    if (
        isinstance(episode_limit, bool)
        or not isinstance(episode_limit, int)
        or not 1 <= episode_limit <= 10000
    ):
        raise ValueError("episode_limit must be an integer from 1 to 10000.")

    tables = {
        row["name"] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    required = {"important_episodes", "records"}
    if not required.issubset(tables):
        missing = ", ".join(sorted(required - tables))
        raise RuntimeError(f"Database is missing required semantic tables: {missing}")

    initialize_semantic_memory_schema(connection)
    record_columns = {
        row["name"] for row in connection.execute("PRAGMA table_info(records)")
    }
    compressed = (
        "r.payload_zlib" if "payload_zlib" in record_columns else "NULL AS payload_zlib"
    )
    codec = (
        "r.payload_codec" if "payload_codec" in record_columns else "NULL AS payload_codec"
    )
    rows = connection.execute(
        f"""
        SELECT episode.memory_id, episode.agent_id, episode.run_id,
               episode.sequence, r.sent_at_ms, r.payload_json,
               {compressed}, {codec}
        FROM important_episodes AS episode
        JOIN records AS r
          ON r.agent_id = episode.agent_id
         AND r.run_id = episode.run_id
         AND r.sequence = episode.sequence
         AND r.message_type = 'observation'
        WHERE episode.agent_id = ?
          AND NOT EXISTS (
              SELECT 1 FROM semantic_episode_scans AS scan
              WHERE scan.agent_id = episode.agent_id
                AND scan.memory_id = episode.memory_id
          )
        ORDER BY episode.memory_id
        LIMIT ?
        """,
        (agent_id, episode_limit),
    ).fetchall()

    impacted_pairs: set[tuple[str, str]] = set()
    inserted_pairs = 0
    skipped_episodes = 0
    now_text = datetime.now(timezone.utc).isoformat(timespec="milliseconds")

    with connection:
        for row in rows:
            payload = _decode_payload(row)
            nodes = extract_concept_nodes(payload)
            pairs = list(itertools.combinations(sorted(nodes), 2))[:MAX_PAIRS_PER_EPISODE]
            if not pairs:
                skipped_episodes += 1
            context_key = _context_key(payload)
            memory_id = int(row["memory_id"])
            for concept_a, concept_b in pairs:
                cursor = connection.execute(
                    """
                    INSERT OR IGNORE INTO semantic_episode_pairs(
                        agent_id, memory_id, run_id, sequence,
                        concept_a, concept_b, context_key, occurred_at_ms
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        agent_id, memory_id, str(row["run_id"]),
                        int(row["sequence"]), concept_a, concept_b,
                        context_key, int(row["sent_at_ms"]),
                    ),
                )
                if cursor.rowcount:
                    inserted_pairs += 1
                impacted_pairs.add((concept_a, concept_b))

            connection.execute(
                """
                INSERT OR IGNORE INTO semantic_episode_scans(
                    agent_id, memory_id, run_id, sequence,
                    concept_count, pair_count, processed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    agent_id, memory_id, str(row["run_id"]),
                    int(row["sequence"]), len(nodes), len(pairs), now_text,
                ),
            )

        for concept_a, concept_b in sorted(impacted_pairs):
            aggregate = connection.execute(
                """
                SELECT COUNT(*) AS support_count,
                       COUNT(DISTINCT run_id) AS distinct_run_count,
                       COUNT(DISTINCT context_key) AS distinct_context_count,
                       MIN(occurred_at_ms) AS first_seen_ms,
                       MAX(occurred_at_ms) AS last_seen_ms
                FROM semantic_episode_pairs
                WHERE agent_id = ? AND concept_a = ? AND concept_b = ?
                """,
                (agent_id, concept_a, concept_b),
            ).fetchone()
            support = int(aggregate["support_count"])
            runs = int(aggregate["distinct_run_count"])
            contexts = int(aggregate["distinct_context_count"])
            label = (
                "repeated_observed_association"
                if (
                    support >= PROMOTION_MINIMUM_SUPPORT
                    and runs >= PROMOTION_MINIMUM_RUNS
                    and contexts >= PROMOTION_MINIMUM_CONTEXTS
                )
                else "co_occurrence_only"
            )
            connection.execute(
                """
                INSERT INTO semantic_associations(
                    agent_id, concept_a, concept_b, support_count,
                    distinct_run_count, distinct_context_count,
                    first_seen_ms, last_seen_ms, evidence_label,
                    causal_claim_allowed, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
                ON CONFLICT(agent_id, concept_a, concept_b) DO UPDATE SET
                    support_count = excluded.support_count,
                    distinct_run_count = excluded.distinct_run_count,
                    distinct_context_count = excluded.distinct_context_count,
                    first_seen_ms = excluded.first_seen_ms,
                    last_seen_ms = excluded.last_seen_ms,
                    evidence_label = excluded.evidence_label,
                    causal_claim_allowed = 0,
                    updated_at = excluded.updated_at
                """,
                (
                    agent_id, concept_a, concept_b, support, runs, contexts,
                    int(aggregate["first_seen_ms"]), int(aggregate["last_seen_ms"]),
                    label, now_text,
                ),
            )

    pending = connection.execute(
        """
        SELECT COUNT(*)
        FROM important_episodes AS episode
        JOIN records AS record
          ON record.agent_id = episode.agent_id
         AND record.run_id = episode.run_id
         AND record.sequence = episode.sequence
         AND record.message_type = 'observation'
        WHERE episode.agent_id = ?
          AND NOT EXISTS (
              SELECT 1 FROM semantic_episode_scans AS scan
              WHERE scan.agent_id = episode.agent_id
                AND scan.memory_id = episode.memory_id
          )
        """,
        (agent_id,),
    ).fetchone()[0]
    return {
        "episodes_scanned": len(rows),
        "episodes_without_pairs": skipped_episodes,
        "new_episode_pair_links": inserted_pairs,
        "association_pairs_updated": len(impacted_pairs),
        "pending_episodes_remaining": int(pending),
        "raw_records_preserved": True,
        "causal_claims_created": 0,
    }


def recall_semantic_associations(
    connection: sqlite3.Connection,
    agent_id: str,
    observation: dict[str, Any],
    *,
    minimum_support: int = 1,
    limit: int = 64,
) -> list[dict[str, Any]]:
    """Return associated concepts that co-occurred with currently observed nodes."""
    if not isinstance(agent_id, str) or not agent_id.strip():
        raise ValueError("agent_id must be a non-empty string.")
    if isinstance(minimum_support, bool) or not isinstance(minimum_support, int) or minimum_support < 1:
        raise ValueError("minimum_support must be a positive integer.")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 256:
        raise ValueError("limit must be an integer from 1 to 256.")
    nodes = extract_concept_nodes(observation)
    if not nodes:
        return []
    tables = {
        row["name"] for row in connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    if "semantic_associations" not in tables:
        return []
    placeholders = ",".join("?" for _ in nodes)
    rows = connection.execute(
        f"""
        SELECT concept_a, concept_b, support_count, distinct_run_count,
               distinct_context_count, first_seen_ms, last_seen_ms,
               evidence_label, causal_claim_allowed
        FROM semantic_associations
        WHERE agent_id = ? AND support_count >= ?
          AND (concept_a IN ({placeholders}) OR concept_b IN ({placeholders}))
        ORDER BY support_count DESC, distinct_run_count DESC,
                 distinct_context_count DESC, concept_a, concept_b
        LIMIT ?
        """,
        (agent_id, minimum_support, *nodes, *nodes, limit),
    ).fetchall()
    present = set(nodes)
    results = []
    for row in rows:
        a = str(row["concept_a"])
        b = str(row["concept_b"])
        matches = sorted({a, b} & present)
        related = sorted({a, b} - present)
        results.append({
            "concept_a": a,
            "concept_b": b,
            "matched_concepts": matches,
            "related_concepts": related,
            "support_count": int(row["support_count"]),
            "distinct_run_count": int(row["distinct_run_count"]),
            "distinct_context_count": int(row["distinct_context_count"]),
            "first_seen_ms": int(row["first_seen_ms"]),
            "last_seen_ms": int(row["last_seen_ms"]),
            "evidence_label": str(row["evidence_label"]),
            "causal_claim_allowed": False,
            "evidence_basis": "salient_episode_concept_co_occurrence",
        })
    return results
