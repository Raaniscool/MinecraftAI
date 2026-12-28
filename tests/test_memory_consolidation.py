"""Tests for evidence-aware episodic consolidation."""
from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
import zlib

from memory.consolidation import (
    CONSOLIDATION_VERSION,
    consolidate_episodes,
    initialize_consolidation_schema,
    load_episode_candidates,
    retrieve_consolidated_memories,
    score_episode,
    select_consolidation_batch,
)
from memory.store import open_database, record_message


BASE_TIME = 1_798_000_000_000


class ConsolidationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.connection = open_database(Path(self.temp_dir.name) / "memory.sqlite3")
        self.agent_id = "minebrain-consolidation-test"

    def tearDown(self) -> None:
        self.connection.close()
        self.temp_dir.cleanup()

    def add_episode(
        self,
        index: int,
        *,
        biome: str = "plains",
        entity_type_id: int = 731,
        entity_name: str | None = None,
        reward: float = -1.5,
        health_loss: float = -1.0,
        hunger_loss: float = -0.5,
        salience: float = 0.8,
        surprise: float = 0.7,
        reason: str = "unexpected_outcome",
        death: bool = False,
        x: float = 4.0,
        action_name: str = "move_forward",
    ) -> int:
        run_id = f"run-{index}"
        first_sequence = 1
        timestamp = BASE_TIME + index * 1000
        previous = {
            "health": 20,
            "hunger": 18,
            "environment": {
                "dimension": "overworld",
                "biome": biome,
                "block_below": "minecraft:grass_block",
            },
            "position": {"x": x, "y": 64, "z": 3},
            "nearby_entities": [
                {
                    "entity_type_id": entity_type_id,
                    "name": entity_name or "unknown",
                    "distance": 4.0,
                }
            ],
        }
        following = dict(previous)
        following["health"] = max(0, 20 - abs(health_loss))
        for sequence, payload in ((1, previous), (2, following)):
            record_message(
                self.connection,
                {
                    "protocol_version": 1,
                    "message_type": "observation",
                    "agent_id": self.agent_id,
                    "run_id": run_id,
                    "sequence": sequence,
                    "sent_at_ms": timestamp + sequence,
                    "payload": payload,
                },
            )

        self.connection.execute(
            """
            INSERT OR IGNORE INTO entity_associations(
                agent_id, entity_type_id, observations, harm_count,
                health_loss_total, death_count, last_seen_ms
            ) VALUES (?, ?, 1, 0, 0.0, 0, ?)
            """,
            (self.agent_id, entity_type_id, timestamp),
        )
        cursor = self.connection.execute(
            """
            INSERT INTO important_episodes(
                agent_id, run_id, sequence, salience, surprise, reason_code, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                self.agent_id, run_id, first_sequence, salience, surprise, reason,
                "2026-12-25T00:00:00.000+00:00",
            ),
        )
        memory_id = int(cursor.lastrowid)
        self.connection.execute(
            """
            INSERT INTO episode_entity_links(memory_id, agent_id, entity_type_id)
            VALUES (?, ?, ?)
            """,
            (memory_id, self.agent_id, entity_type_id),
        )
        components = {
            "health_loss": health_loss,
            "hunger_loss": hunger_loss,
            "death": -8.0 if death else 0.0,
        }
        self.connection.execute(
            """
            INSERT INTO transitions(
                agent_id, run_id, observation_sequence, next_observation_sequence,
                action_index, action_name, action_parameters_json,
                old_log_probability, value_estimate, reward,
                reward_components_json, done, created_at
            ) VALUES (?, ?, 1, 2, 0, ?, '{}', -0.5, 0.1, ?, ?, ?, ?)
            """,
            (
                self.agent_id, run_id, action_name, reward,
                json.dumps(components), int(death),
                "2026-12-25T00:00:00.000+00:00",
            ),
        )
        self.connection.commit()
        return memory_id

    def test_schema_extension_is_additive_and_does_not_bump_user_version(self):
        before_version = self.connection.execute("PRAGMA user_version").fetchone()[0]
        self.add_episode(1)
        before_records = self.connection.execute(
            "SELECT COUNT(*) FROM records"
        ).fetchone()[0]

        initialize_consolidation_schema(self.connection)
        initialize_consolidation_schema(self.connection)

        after_version = self.connection.execute("PRAGMA user_version").fetchone()[0]
        after_records = self.connection.execute(
            "SELECT COUNT(*) FROM records"
        ).fetchone()[0]
        self.assertEqual(after_version, before_version)
        self.assertEqual(after_records, before_records)
        self.assertEqual(
            self.connection.execute("PRAGMA foreign_key_check").fetchall(), []
        )

    def test_preview_loads_existing_episodes_without_creating_tables(self):
        self.add_episode(1)
        candidates = load_episode_candidates(self.connection, self.agent_id)
        self.assertEqual(len(candidates), 1)
        candidate = candidates[0]
        self.assertEqual(candidate.action_name, "move_forward")
        self.assertEqual(candidate.entity_type_ids, (731,))
        self.assertAlmostEqual(candidate.health_loss, 1.0)
        self.assertAlmostEqual(candidate.hunger_loss, 0.5)
        self.assertEqual(candidate.context["biome"], "plains")
        self.assertFalse(candidate.death_observed)

        tables = {
            row["name"] for row in self.connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            )
        }
        self.assertNotIn("episode_consolidation_links", tables)

    def test_diversity_limit_prevents_one_context_dominating_batch(self):
        for index in range(1, 5):
            self.add_episode(index, biome="plains", entity_type_id=731, x=4.0)
        self.add_episode(5, biome="forest", entity_type_id=732, x=400.0)
        candidates = load_episode_candidates(self.connection, self.agent_id)
        selected = select_consolidation_batch(
            candidates,
            now_ms=BASE_TIME + 10000,
            limit=5,
            maximum_per_cluster=2,
        )
        counts = {}
        for scored in selected:
            key = scored.candidate.cluster_key
            counts[key] = counts.get(key, 0) + 1
        self.assertLessEqual(max(counts.values()), 2)
        self.assertGreaterEqual(len(counts), 2)

    def test_death_and_negative_outcomes_are_preserved_as_high_value_evidence(self):
        self.add_episode(1, death=True, reward=-8.0, reason="terminal_death")
        candidate = load_episode_candidates(self.connection, self.agent_id)[0]
        scored = score_episode(candidate, now_ms=BASE_TIME + 5000)
        self.assertTrue(candidate.death_observed)
        self.assertGreater(scored.score, 0.0)
        self.assertEqual(scored.signals["reward_magnitude"], 1.0)

    def test_old_episodes_decay_but_never_become_zero_automatically(self):
        self.add_episode(1, reward=4.0, health_loss=-4.0, reason="new_entity_association")
        candidate = load_episode_candidates(self.connection, self.agent_id)[0]
        fresh = score_episode(candidate, now_ms=candidate.occurred_at_ms)
        old = score_episode(
            candidate,
            now_ms=candidate.occurred_at_ms + 365 * 24 * 60 * 60 * 1000,
        )
        self.assertGreater(fresh.score, old.score)
        self.assertGreater(old.score, 0.0)

    def test_summary_format_version_tracks_stable_entity_name_context(self):
        self.assertEqual(CONSOLIDATION_VERSION, 2)

    def test_apply_creates_compact_cluster_without_deleting_raw_experience(self):
        self.add_episode(1, biome="plains", entity_type_id=731)
        self.add_episode(2, biome="plains", entity_type_id=731)
        self.add_episode(3, biome="forest", entity_type_id=732)
        before_records = self.connection.execute(
            "SELECT COUNT(*) FROM records"
        ).fetchone()[0]
        before_transitions = self.connection.execute(
            "SELECT COUNT(*) FROM transitions"
        ).fetchone()[0]
        before_episodes = self.connection.execute(
            "SELECT COUNT(*) FROM important_episodes"
        ).fetchone()[0]

        result = consolidate_episodes(
            self.connection,
            self.agent_id,
            now_ms=BASE_TIME + 10000,
            limit=8,
            maximum_per_cluster=4,
        )
        self.assertEqual(result["newly_consolidated"], 3)
        self.assertTrue(result["raw_records_preserved"])
        self.assertEqual(result["causal_claims_created"], 0)
        self.assertEqual(
            self.connection.execute("SELECT COUNT(*) FROM records").fetchone()[0],
            before_records,
        )
        self.assertEqual(
            self.connection.execute("SELECT COUNT(*) FROM transitions").fetchone()[0],
            before_transitions,
        )
        self.assertEqual(
            self.connection.execute("SELECT COUNT(*) FROM important_episodes").fetchone()[0],
            before_episodes,
        )
        self.assertEqual(
            self.connection.execute("PRAGMA foreign_key_check").fetchall(), []
        )
        clusters = self.connection.execute(
            "SELECT episode_count, causal_claim_allowed FROM consolidated_memory_clusters"
        ).fetchall()
        self.assertEqual(sum(row["episode_count"] for row in clusters), 3)
        self.assertTrue(all(row["causal_claim_allowed"] == 0 for row in clusters))
        stored_evidence = json.loads(
            self.connection.execute(
                "SELECT evidence_json FROM episode_consolidation_links LIMIT 1"
            ).fetchone()["evidence_json"]
        )
        self.assertEqual(stored_evidence["summary_version"], 2)
        self.assertIn("entity_names", stored_evidence)

    def test_apply_is_idempotent(self):
        self.add_episode(1)
        first = consolidate_episodes(
            self.connection, self.agent_id, now_ms=BASE_TIME + 5000
        )
        second = consolidate_episodes(
            self.connection, self.agent_id, now_ms=BASE_TIME + 6000
        )
        self.assertEqual(first["newly_consolidated"], 1)
        self.assertEqual(second["candidate_count"], 0)
        self.assertEqual(second["newly_consolidated"], 0)
        self.assertEqual(
            self.connection.execute(
                "SELECT COUNT(*) FROM episode_consolidation_links"
            ).fetchone()[0],
            1,
        )

    def test_recall_returns_contextually_relevant_cluster_and_no_causal_claim(self):
        self.add_episode(1, biome="plains", entity_type_id=731)
        consolidate_episodes(
            self.connection, self.agent_id, now_ms=BASE_TIME + 5000
        )
        recalled = retrieve_consolidated_memories(
            self.connection,
            self.agent_id,
            {
                "environment": {"dimension": "overworld", "biome": "plains"},
                "nearby_entities": [{"entity_type_id": 731}],
            },
        )
        self.assertEqual(len(recalled), 1)
        self.assertGreater(recalled[0]["similarity"], 0.9)
        self.assertFalse(recalled[0]["causal_claim_allowed"])
        self.assertEqual(recalled[0]["episode_count"], 1)

    def test_recall_candidate_scan_is_bounded_and_reports_cap(self):
        self.add_episode(1, biome="plains", entity_type_id=731)
        consolidate_episodes(
            self.connection, self.agent_id, now_ms=BASE_TIME + 5000
        )
        recalled = retrieve_consolidated_memories(
            self.connection,
            self.agent_id,
            {
                "environment": {"dimension": "overworld", "biome": "plains"},
                "nearby_entities": [{"entity_type_id": 731}],
            },
            candidate_limit=1,
        )
        self.assertEqual(len(recalled), 1)
        self.assertTrue(recalled[0]["candidate_scan_capped"])

    def test_recall_matches_stable_entity_name_across_registry_id_changes(self):
        self.add_episode(1, biome="plains", entity_type_id=731, entity_name="zombie")
        consolidate_episodes(
            self.connection, self.agent_id, now_ms=BASE_TIME + 5000
        )
        recalled = retrieve_consolidated_memories(
            self.connection,
            self.agent_id,
            {
                "environment": {"dimension": "overworld", "biome": "plains"},
                "nearby_entities": [
                    {"entity_type_id": 999, "name": "zombie"}
                ],
            },
        )
        self.assertEqual(len(recalled), 1)
        self.assertEqual(recalled[0]["entity_match_basis"], "stable_entity_names")
        self.assertGreater(recalled[0]["similarity"], 0.9)

    def test_recall_ignores_unrelated_context(self):
        self.add_episode(1, biome="plains", entity_type_id=731)
        consolidate_episodes(
            self.connection, self.agent_id, now_ms=BASE_TIME + 5000
        )
        recalled = retrieve_consolidated_memories(
            self.connection,
            self.agent_id,
            {
                "environment": {"dimension": "the_end", "biome": "end_barrens"},
                "nearby_entities": [{"entity_type_id": 9999}],
            },
        )
        self.assertEqual(recalled, [])

    def test_reads_zlib_compressed_observation_payloads(self):
        memory_id = self.add_episode(1)
        row = self.connection.execute(
            """
            SELECT record_id, payload_json FROM records
            WHERE agent_id = ? AND run_id = 'run-1' AND sequence = 1
            """,
            (self.agent_id,),
        ).fetchone()
        payload = row["payload_json"].encode("utf-8")
        self.connection.execute("ALTER TABLE records ADD COLUMN payload_zlib BLOB")
        self.connection.execute("ALTER TABLE records ADD COLUMN payload_codec TEXT")
        self.connection.execute(
            """
            UPDATE records
            SET payload_json = '{}', payload_zlib = ?, payload_codec = 'zlib-json-v1'
            WHERE record_id = ?
            """,
            (zlib.compress(payload, level=6), row["record_id"]),
        )
        self.connection.commit()

        candidates = load_episode_candidates(self.connection, self.agent_id)
        self.assertEqual(len(candidates), 1)
        self.assertEqual(candidates[0].memory_id, memory_id)
        self.assertEqual(candidates[0].context["biome"], "plains")

    def test_invalid_arguments_are_rejected(self):
        with self.assertRaises(ValueError):
            load_episode_candidates(self.connection, "", candidate_limit=10)
        self.add_episode(1)
        candidate = load_episode_candidates(self.connection, self.agent_id)[0]
        with self.assertRaises(ValueError):
            score_episode(candidate, now_ms=candidate.occurred_at_ms - 1)
        with self.assertRaises(ValueError):
            select_consolidation_batch(
                [candidate], now_ms=BASE_TIME + 10000, limit=0
            )


if __name__ == "__main__":
    unittest.main()
