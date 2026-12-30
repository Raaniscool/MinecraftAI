"""Tests for MINEBRAIN's compact, experience-driven cognitive memory."""
from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from memory.cognitive import (
    CognitiveMemory,
    MEMORY_ENTITY_FEATURES_PER_TARGET,
    MEMORY_ENTITY_TARGET_COUNT,
    MEMORY_FEATURE_COUNT,
    MEMORY_SUMMARY_FEATURE_COUNT,
)
from memory.store import open_database, record_message


class CognitiveMemoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.connection = open_database(
            Path(self.temp_dir.name) / "cognitive.sqlite3"
        )
        self.memory = CognitiveMemory(
            self.connection, "minebrain-test", "run-cognitive"
        )

    def tearDown(self) -> None:
        self.connection.close()
        self.temp_dir.cleanup()

    def record_observation(self, sequence: int, payload: dict) -> None:
        record_message(
            self.connection,
            {
                "protocol_version": 1,
                "message_type": "observation",
                "agent_id": "minebrain-test",
                "run_id": "run-cognitive",
                "sequence": sequence,
                "sent_at_ms": 1_798_000_000_000 + sequence * 1000,
                "payload": payload,
            },
        )

    @staticmethod
    def observation(entity_type_id: int, health: float = 20.0) -> dict:
        entities = []
        if entity_type_id > 0:
            entities.append({
                "entity_type_id": entity_type_id,
                "name": "unfamiliar_registry_entry",
                "distance": 3.0,
            })
        return {
            "health": health,
            "hunger": 20,
            "nearby_entities": entities,
        }

    def test_association_is_learned_from_outcome_not_entity_name(self) -> None:
        previous = self.observation(731, health=20.0)
        previous["recent_damage_sources"] = [{
            "name": "unfamiliar_registry_entry",
            "entity_type_id": 731,
            "type": "mob",
        }]
        current = self.observation(731, health=18.0)
        current["recent_damage_sources"] = previous["recent_damage_sources"]
        self.record_observation(1, previous)
        self.record_observation(2, current)

        result = self.memory.learn_transition(
            previous,
            current,
            reward=-0.21,
            reward_components={"health_loss": -0.2},
            done=False,
            observation_sequence=1,
        )

        row = self.connection.execute(
            """
            SELECT observations, harm_count, health_loss_total
            FROM entity_associations
            WHERE agent_id = ? AND entity_type_id = ?
            """,
            ("minebrain-test", 731),
        ).fetchone()
        self.assertEqual(row["observations"], 1)
        self.assertEqual(row["harm_count"], 1)
        self.assertAlmostEqual(row["health_loss_total"], 2.0)
        self.assertTrue(result["harm_observed"])
        self.assertEqual(result["entity_types_updated"], 1)

        context = self.memory.observe(current, sequence=2)
        self.assertEqual(len(context["features"]), MEMORY_SUMMARY_FEATURE_COUNT)
        self.assertGreater(context["features"][1], 0.5)
        self.assertEqual(
            len(context["entity_features"]),
            MEMORY_ENTITY_TARGET_COUNT * MEMORY_ENTITY_FEATURES_PER_TARGET,
        )
        self.assertAlmostEqual(context["entity_features"][0], 0.75)
        self.assertAlmostEqual(context["entity_features"][1], 1.0 / 9.0)
        self.assertAlmostEqual(context["entity_features"][2], 0.8)
        self.assertAlmostEqual(context["entity_features"][3], 0.25)
        self.assertEqual(context["salient_entities"][0]["entity_type_id"], 731)

    def test_same_damage_source_event_is_not_counted_twice_across_frames(self) -> None:
        previous = self.observation(731, health=20.0)
        current = self.observation(731, health=18.0)
        current["recent_damage_sources"] = [{
            "name": "zombie",
            "entity_type_id": 54,
            "type": "mob",
            "observed_at_ms": 123456789,
            "age_ms": 100,
        }]
        self.record_observation(1, previous)
        self.record_observation(2, current)

        self.memory.learn_transition(
            previous,
            current,
            reward=-0.21,
            reward_components={"health_loss": -0.2},
            done=False,
            observation_sequence=1,
        )

        repeated_previous = current
        repeated_current = {
            **current,
            "recent_damage_sources": [{
                **current["recent_damage_sources"][0],
                "age_ms": 900,
            }],
        }
        self.record_observation(3, repeated_current)
        self.memory.learn_transition(
            repeated_previous,
            repeated_current,
            reward=-0.01,
            reward_components={"step_cost": -0.01},
            done=False,
            observation_sequence=2,
        )

        source_entity = self.connection.execute(
            """
            SELECT observations, harm_count, death_count
            FROM entity_associations
            WHERE agent_id = ? AND entity_type_id = ?
            """,
            ("minebrain-test", 54),
        ).fetchone()
        self.assertEqual(source_entity["observations"], 1)
        self.assertEqual(source_entity["harm_count"], 1)
        self.assertEqual(source_entity["death_count"], 0)

        nearby_entity = self.connection.execute(
            """
            SELECT observations, harm_count, death_count
            FROM entity_associations
            WHERE agent_id = ? AND entity_type_id = ?
            """,
            ("minebrain-test", 731),
        ).fetchone()
        self.assertEqual(nearby_entity["observations"], 2)
        self.assertEqual(nearby_entity["harm_count"], 0)
        self.assertEqual(nearby_entity["death_count"], 0)

        damage_cue = self.connection.execute(
            """
            SELECT observations, negative_count
            FROM nel_concept_associations
            WHERE agent_id = ? AND concept_key = ?
            """,
            ("minebrain-test", "damage_source:zombie"),
        ).fetchone()
        self.assertEqual(damage_cue["observations"], 1)
        self.assertEqual(damage_cue["negative_count"], 1)

    def test_unknown_source_type_still_links_registry_entity_id(self) -> None:
        previous = self.observation(0, health=20.0)
        current = self.observation(0, health=18.0)
        current["recent_damage_sources"] = [{
            "name": "zombie",
            "entity_type_id": 54,
            "type": "unknown",
            "observed_at_ms": 123456789,
            "age_ms": 100,
        }]
        self.record_observation(1, previous)
        self.record_observation(2, current)

        self.memory.learn_transition(
            previous,
            current,
            reward=-0.21,
            reward_components={"health_loss": -0.2},
            done=False,
            observation_sequence=1,
        )

        row = self.connection.execute(
            """
            SELECT observations, harm_count, health_loss_total
            FROM entity_associations
            WHERE agent_id = ? AND entity_type_id = ?
            """,
            ("minebrain-test", 54),
        ).fetchone()
        self.assertIsNotNone(row)
        self.assertEqual(row["observations"], 1)
        self.assertEqual(row["harm_count"], 1)
        self.assertAlmostEqual(row["health_loss_total"], 2.0)

    def test_repeated_safe_exposure_reduces_learned_harm_estimate(self) -> None:
        entity_id = 911
        for sequence in range(1, 13):
            observation = self.observation(entity_id)
            self.record_observation(sequence, observation)
            self.memory.learn_transition(
                observation,
                observation,
                reward=-0.01,
                reward_components={"step_cost": -0.01},
                done=False,
                observation_sequence=sequence,
            )

        context = self.memory.build_context(self.observation(entity_id))
        self.assertLess(context["features"][1], 0.1)
        self.assertGreater(context["features"][3], 0.5)

    def test_semantic_association_survives_memory_recreation(self) -> None:
        previous = self.observation(812, health=20.0)
        previous["recent_damage_sources"] = [{
            "name": "unfamiliar_registry_entry",
            "entity_type_id": 812,
            "type": "mob",
        }]
        current = self.observation(812, health=18.0)
        current["recent_damage_sources"] = previous["recent_damage_sources"]
        self.record_observation(1, previous)
        self.record_observation(2, current)
        self.memory.learn_transition(
            previous,
            current,
            reward=-0.2,
            reward_components={"health_loss": -0.2},
            done=False,
            observation_sequence=1,
        )

        restarted_memory = CognitiveMemory(
            self.connection, "minebrain-test", "run-after-restart"
        )
        context = restarted_memory.build_context(self.observation(812))
        self.assertGreater(context["features"][1], 0.7)
        self.assertGreater(context["features"][3], 0.0)
        self.assertEqual(context["working_memory_size"], 0)

    def test_death_is_preserved_as_a_compact_episode_reference(self) -> None:
        previous = self.observation(731, health=1.0)
        previous["recent_damage_sources"] = [{
            "name": "unfamiliar_registry_entry",
            "entity_type_id": 731,
            "type": "mob",
        }]
        self.record_observation(1, previous)
        result = self.memory.learn_transition(
            previous,
            previous,
            reward=-2.0,
            reward_components={"death": -2.0},
            done=True,
            observation_sequence=1,
        )

        episode = self.connection.execute(
            """
            SELECT sequence, salience, reason_code
            FROM important_episodes
            WHERE agent_id = ?
            """,
            ("minebrain-test",),
        ).fetchone()
        self.assertIsNotNone(episode)
        self.assertEqual(episode["sequence"], 1)
        self.assertEqual(episode["reason_code"], "terminal_death")
        self.assertGreaterEqual(episode["salience"], 0.9)
        self.assertTrue(result["episode_stored"])

        linked = self.connection.execute(
            """
            SELECT COUNT(*)
            FROM episode_entity_links
            WHERE agent_id = ? AND entity_type_id = ?
            """,
            ("minebrain-test", 731),
        ).fetchone()[0]
        self.assertEqual(linked, 1)

        recalled = self.memory.build_context(previous)
        self.assertEqual(recalled["recalled_episode_count"], 1)
        self.assertGreaterEqual(recalled["features"][8], 0.9)
        self.assertGreater(recalled["features"][9], 0.0)
        self.assertEqual(recalled["salient_entities"][0]["episode_count"], 1)
        observed_recall = self.memory.observe(previous, sequence=2)
        self.assertGreaterEqual(observed_recall["entity_features"][2], 0.9)
        self.assertGreater(observed_recall["entity_features"][3], 0.0)

        restarted_memory = CognitiveMemory(
            self.connection, "minebrain-test", "run-after-death"
        )
        after_restart = restarted_memory.build_context(previous)
        self.assertEqual(after_restart["recalled_episode_count"], 1)
        self.assertEqual(after_restart["working_memory_size"], 0)

        columns = {
            row["name"]
            for row in self.connection.execute(
                "PRAGMA table_info(important_episodes)"
            )
        }
        self.assertNotIn("payload_json", columns)

    def test_player_entities_are_excluded_from_mob_harm_associations(self) -> None:
        previous = {
            "health": 20.0,
            "hunger": 20,
            "nearby_entities": [{
                "entity_type_id": 128,
                "name": "player",
                "type": "player",
                "username": "another-player",
                "distance": 2.0,
            }],
        }
        current = {**previous, "health": 18.0}
        self.record_observation(1, previous)
        self.record_observation(2, current)

        result = self.memory.learn_transition(
            previous,
            current,
            reward=-0.21,
            reward_components={"health_loss": -0.2},
            done=False,
            observation_sequence=1,
        )

        self.assertEqual(result["entity_types_updated"], 0)
        self.assertEqual(self.memory.summary()["learned_entity_associations"], 0)

    def test_extended_memory_recall_is_available_without_optional_tables(self) -> None:
        context = self.memory.build_context(self.observation(731))
        self.assertEqual(context["consolidated_memories"], [])
        self.assertEqual(context["semantic_associations"], [])
        self.assertEqual(context["transferred_memories"], [])
        self.assertEqual(context["transferred_semantic_associations"], [])
        self.assertEqual(len(context["features"]), MEMORY_SUMMARY_FEATURE_COUNT)
        self.assertEqual(
            len(context["entity_features"]),
            MEMORY_ENTITY_TARGET_COUNT * MEMORY_ENTITY_FEATURES_PER_TARGET,
        )

    def test_extended_memory_recall_exposes_local_and_transferred_knowledge(self) -> None:
        from memory.agent_transfer import initialize_transfer_schema
        from memory.consolidation import initialize_consolidation_schema
        from memory.semantic import initialize_semantic_memory_schema

        observation = self.observation(731)
        self.record_observation(1, observation)
        initialize_consolidation_schema(self.connection)
        initialize_semantic_memory_schema(self.connection)
        initialize_transfer_schema(self.connection)
        timestamp = "2026-12-25T00:00:00.000+00:00"

        self.connection.execute(
            """
            INSERT INTO consolidated_memory_clusters(
                agent_id, cluster_key, episode_count, score_sum, reward_sum,
                health_loss_sum, hunger_loss_sum, death_count, first_seen_ms,
                last_seen_ms, context_json, entity_support_json,
                representative_memory_ids_json, evidence_basis,
                causal_claim_allowed, updated_at
            ) VALUES (?, 'plains-entity-cluster', 2, 1.6, -1.0, 2.0, 1.0,
                      0, 100, 200, ?, '{}', '[1,2]',
                      'observed_episode_summary', 0, ?)
            """,
            (
                "minebrain-test",
                '{"dimension":"overworld","biome":"plains","entity_type_ids":[731]}',
                timestamp,
            ),
        )
        self.connection.execute(
            """
            INSERT INTO semantic_associations(
                agent_id, concept_a, concept_b, support_count, distinct_run_count,
                distinct_context_count, first_seen_ms, last_seen_ms, evidence_label,
                causal_claim_allowed, updated_at
            ) VALUES (?, 'entity:unfamiliar_registry_entry', 'item:iron_ingot',
                      3, 2, 2, 100, 200, 'co_occurrence_only', 0, ?)
            """,
            ("minebrain-test", timestamp),
        )
        self.connection.execute(
            """
            INSERT INTO transferred_memory_clusters(
                target_agent_id, source_agent_id, source_cluster_key, transfer_hash,
                episode_count, mean_score, mean_reward, mean_health_loss,
                mean_hunger_loss, death_fraction, context_json, entity_support_json,
                representative_memory_ids_json, evidence_basis,
                causal_claim_allowed, imported_at
            ) VALUES (?, 'other-agent', 'shared-cluster', 'digest', 3, 0.8, -1.0,
                      1.0, 0.5, 0.0,
                      '{"dimension":"overworld","biome":"plains","entity_type_ids":[731]}',
                      '{"731":2}', '[1,2,3]', 'transferred_observational_summary',
                      0, ?)
            """,
            ("minebrain-test", timestamp),
        )
        self.connection.execute(
            """
            INSERT INTO transferred_semantic_associations(
                target_agent_id, source_agent_id, concept_a, concept_b, transfer_hash,
                support_count, distinct_run_count, distinct_context_count,
                evidence_label, causal_claim_allowed, imported_at
            ) VALUES (?, 'other-agent', 'entity:unfamiliar_registry_entry',
                      'item:iron_ingot', 'digest', 4, 3, 2,
                      'co_occurrence_only', 0, ?)
            """,
            ("minebrain-test", timestamp),
        )
        self.connection.commit()

        context = self.memory.build_context(observation)
        self.assertEqual(context["consolidated_memories"][0]["cluster_key"], "plains-entity-cluster")
        self.assertEqual(context["semantic_associations"][0]["related_concepts"], ["item:iron_ingot"])
        self.assertEqual(context["transferred_memories"][0]["source_agent_id"], "other-agent")
        self.assertEqual(
            context["transferred_semantic_associations"][0]["source_agent_id"],
            "other-agent",
        )
        self.assertFalse(context["semantic_associations"][0]["causal_claim_allowed"])
        self.assertFalse(context["transferred_semantic_associations"][0]["causal_claim_allowed"])

    def test_unattributed_damage_does_not_blame_cooccurring_context(self) -> None:
        block_observation = {
            "health": 20.0,
            "hunger": 20,
            "environment": {"block_below": "crimson_nylium"},
            "inventory": {
                "slots": [{"item": {"is_food": True, "count": 2}}],
                "equipment": {
                    "helmet": {
                        "name": "iron_helmet",
                        "durability_used": 150,
                        "max_durability": 165,
                    },
                    "chestplate": None,
                    "leggings": None,
                    "boots": None,
                    "main_hand": {"name": "wooden_sword"},
                    "offhand": None,
                },
            },
            "nearby_entities": [],
        }

        sequence = 1
        for _ in range(4):
            previous = dict(block_observation)
            current = {**block_observation, "health": 18.0}
            self.record_observation(sequence, previous)
            self.record_observation(sequence + 1, current)
            self.memory.learn_transition(
                previous,
                current,
                reward=-0.21,
                reward_components={"health_loss": -0.2},
                done=False,
                observation_sequence=sequence,
            )
            sequence += 2

        before_context = self.memory.build_context(block_observation)
        before = next(
            item for item in before_context["negative_experience"]["observed_concepts"]
            if item["concept_key"] == "environment:block_below:crimson_nylium"
        )
        self.assertEqual(before["observations"], 4)
        self.assertEqual(before["negative_count"], 0)
        self.assertEqual(before["death_count"], 0)
        self.assertEqual(before["mean_health_loss"], 0.0)
        self.assertFalse(before["causal_claim_allowed"])
        self.assertLess(before["risk_signal"], 0.25)
        self.assertLess(before_context["features"][1], 0.25)
        observed_keys = {
            item["concept_key"]: item
            for item in before_context["negative_experience"]["observed_concepts"]
        }
        self.assertIn("inventory:food_available:true", observed_keys)
        self.assertIn("equipment:helmet:iron_helmet", observed_keys)
        self.assertIn("equipment:helmet:wear:high", observed_keys)
        self.assertIn("equipment:armor_coverage:1_of_4", observed_keys)

        for _ in range(12):
            previous = dict(block_observation)
            current = dict(block_observation)
            self.record_observation(sequence, previous)
            self.record_observation(sequence + 1, current)
            self.memory.learn_transition(
                previous,
                current,
                reward=-0.01,
                reward_components={"step_cost": -0.01},
                done=False,
                observation_sequence=sequence,
            )
            sequence += 2

        after_context = self.memory.build_context(block_observation)
        after = next(
            item for item in after_context["negative_experience"]["observed_concepts"]
            if item["concept_key"] == "environment:block_below:crimson_nylium"
        )
        self.assertEqual(after["observations"], 16)
        self.assertEqual(after["negative_count"], 0)
        self.assertEqual(after["death_count"], 0)
        self.assertLess(after["risk_signal"], before["risk_signal"])

    def test_death_keeps_context_but_only_attributes_harm_to_explicit_source(self) -> None:
        earlier = {
            "health": 20.0,
            "hunger": 18,
            "environment": {
                "block_below": "lava",
                "weather": "rain",
                "dimension": "the_nether",
            },
            "status_effects": [{
                "id": 17,
                "name": "hunger",
                "amplifier": 0,
                "duration": 180,
            }],
            "nearby_entities": [],
        }
        middle = {
            **earlier,
            "health": 10.0,
            "hunger": 12,
            "environment": {
                "block_below": "lava",
                "weather": "rain",
                "dimension": "overworld",
            },
            "recent_damage_sources": [{"name": "zombie", "entity_type_id": 54}],
        }
        final = {
            **middle,
            "health": 1.0,
            "hunger": 2,
            "environment": {
                "block_below": "stone",
                "weather": "clear",
                "dimension": "overworld",
            },
        }

        for sequence, observation in enumerate((earlier, middle, final), start=1):
            self.record_observation(sequence, observation)
            self.memory.observe(observation, sequence=sequence)

        result = self.memory.learn_transition(
            final,
            final,
            reward=-8.0,
            reward_components={"death": -8.0},
            done=True,
            observation_sequence=3,
            policy_action_attempted=False,
        )

        rows = {
            row["concept_key"]: dict(row)
            for row in self.connection.execute(
                """
                SELECT concept_key, observations, negative_count, death_count
                FROM nel_concept_associations
                WHERE agent_id = ?
                """,
                ("minebrain-test",),
            )
        }
        self.assertEqual(rows["environment:block_below:lava"]["death_count"], 0)
        self.assertEqual(rows["environment:block_below:lava"]["negative_count"], 0)
        self.assertEqual(rows["environment:weather:rain"]["death_count"], 0)
        self.assertEqual(rows["environment:weather:rain"]["negative_count"], 0)
        self.assertEqual(rows["status_effect:hunger"]["death_count"], 0)
        self.assertEqual(rows["status_effect:hunger"]["negative_count"], 0)
        self.assertEqual(rows["damage_source:zombie"]["death_count"], 1)
        self.assertNotIn("environment:dimension:the_nether", rows)
        self.assertEqual(rows["outcome:death"]["death_count"], 1)
        self.assertIn("environment:block_below:lava", result["death_credit_concepts"])
        self.assertEqual(result["death_credit_window_observations"], 3)

        recalled = self.memory.build_context(final)
        self.assertEqual(recalled["death_experience"]["observed_deaths"], 1)
        self.assertTrue(recalled["death_experience"]["death_is_negative"])
        # The old life's short-term context is cleared after recording death.
        self.assertEqual(len(self.memory.working), 0)

    def test_terminal_refresh_updates_last_frame_without_double_counting(self) -> None:
        initial = {
            "health": 2.0,
            "hunger": 4,
            "environment": {"block_below": "stone"},
            "nearby_entities": [],
        }
        self.record_observation(1, initial)
        self.memory.observe(initial, sequence=1)
        before_size = len(self.memory.working)

        terminal = {
            **initial,
            "environment": {"block_below": "lava"},
            "recent_damage_sources": [{
                "name": "zombie", "entity_type_id": 54, "type": "mob"
            }],
        }
        self.memory.refresh_latest_observation(terminal)
        self.assertEqual(len(self.memory.working), before_size)

        result = self.memory.learn_transition(
            terminal,
            terminal,
            reward=-8.0,
            reward_components={"death": -8.0},
            done=True,
            observation_sequence=1,
            policy_action_attempted=False,
        )
        self.assertIn("environment:block_below:lava", result["death_credit_concepts"])
        self.assertIn("damage_source:zombie", result["death_credit_concepts"])
        self.assertEqual(result["death_credit_window_observations"], 1)

    def test_unattempted_death_records_outcome_without_blaming_context_or_nearby_mob(self) -> None:
        previous = {
            "health": 2.0,
            "hunger": 4,
            "environment": {"block_below": "lava"},
            "nearby_entities": [{
                "entity_type_id": 731,
                "name": "zombie",
                "distance": 2.0,
            }],
        }
        self.record_observation(1, previous)
        result = self.memory.learn_transition(
            previous,
            previous,
            reward=-8.0,
            reward_components={"death": -8.0},
            done=True,
            observation_sequence=1,
            policy_action_attempted=False,
        )

        self.assertTrue(result["death_observed"])
        self.assertTrue(result["episode_stored"])
        self.assertEqual(result["entity_types_updated"], 1)
        self.assertEqual(result["context_concepts_updated"], 4)
        linked_entities = self.connection.execute(
            "SELECT COUNT(*) FROM episode_entity_links WHERE agent_id = ?",
            ("minebrain-test",),
        ).fetchone()[0]
        self.assertEqual(linked_entities, 0)
        entity_row = self.connection.execute(
            """
            SELECT observations, harm_count, death_count
            FROM entity_associations
            WHERE agent_id = ? AND entity_type_id = ?
            """,
            ("minebrain-test", 731),
        ).fetchone()
        self.assertIsNotNone(entity_row)
        self.assertEqual(entity_row["observations"], 1)
        self.assertEqual(entity_row["harm_count"], 0)
        self.assertEqual(entity_row["death_count"], 0)

        concepts = {
            row["concept_key"]: row["negative_count"]
            for row in self.connection.execute(
                """
                SELECT concept_key, negative_count
                FROM nel_concept_associations
                WHERE agent_id = ?
                """,
                ("minebrain-test",),
            )
        }
        self.assertEqual(concepts["environment:block_below:lava"], 0)
        self.assertEqual(concepts["state:low_health"], 0)
        self.assertEqual(concepts["state:low_hunger"], 0)
        self.assertEqual(concepts["outcome:death"], 1)
        self.assertNotIn("entity:zombie", concepts)

        # A fresh run object represents the post-respawn memory view. The
        # learned death/context association remains in the persistent store.
        after_respawn = CognitiveMemory(
            self.connection, "minebrain-test", "run-after-respawn"
        )
        recalled = after_respawn.build_context(previous)["negative_experience"]
        lava = next(
            item for item in recalled["observed_concepts"]
            if item["concept_key"] == "environment:block_below:lava"
        )
        self.assertEqual(lava["death_count"], 0)
        self.assertLess(lava["risk_signal"], 0.1)

    def test_explicit_damage_source_survives_visible_entity_cap(self) -> None:
        nearby_entities = [
            {
                "entity_type_id": entity_type_id,
                "name": f"nearby_{entity_type_id}",
                "distance": float(entity_type_id),
            }
            for entity_type_id in range(1, 11)
        ]
        previous = {
            "health": 20.0,
            "hunger": 20,
            "nearby_entities": nearby_entities,
        }
        current = {
            **previous,
            "health": 18.0,
            "recent_damage_sources": [{
                "name": "high_id_attacker",
                "entity_type_id": 999,
                "type": "mob",
                "observed_at_ms": 1_798_000_002_000,
                "age_ms": 100,
            }],
        }
        self.record_observation(1, previous)
        self.record_observation(2, current)

        result = self.memory.learn_transition(
            previous,
            current,
            reward=-0.21,
            reward_components={"health_loss": -0.2},
            done=False,
            observation_sequence=1,
        )

        rows = {
            row["entity_type_id"]: row
            for row in self.connection.execute(
                """
                SELECT entity_type_id, observations, harm_count, health_loss_total
                FROM entity_associations
                WHERE agent_id = ?
                """,
                ("minebrain-test",),
            )
        }
        self.assertEqual(result["entity_types_updated"], 8)
        self.assertEqual(set(rows), set(range(1, 8)) | {999})
        self.assertEqual(rows[999]["observations"], 1)
        self.assertEqual(rows[999]["harm_count"], 1)
        self.assertAlmostEqual(rows[999]["health_loss_total"], 2.0)
        self.assertTrue(all(rows[entity_id]["harm_count"] == 0 for entity_id in range(1, 8)))
        self.assertTrue(all(rows[entity_id]["health_loss_total"] == 0.0 for entity_id in range(1, 8)))

    def test_multiple_nearby_mob_types_are_not_all_labelled_harmful(self) -> None:
        previous = {
            "health": 20.0,
            "hunger": 20,
            "nearby_entities": [
                {"entity_type_id": 731, "name": "zombie", "distance": 2.0},
                {"entity_type_id": 732, "name": "skeleton", "distance": 3.0},
            ],
        }
        current = {**previous, "health": 18.0}
        self.record_observation(1, previous)
        self.record_observation(2, current)
        result = self.memory.learn_transition(
            previous,
            current,
            reward=-0.21,
            reward_components={"health_loss": -0.2},
            done=False,
            observation_sequence=1,
            policy_action_attempted=True,
        )

        rows = self.connection.execute(
            """
            SELECT entity_type_id, observations, harm_count, health_loss_total, death_count
            FROM entity_associations
            WHERE agent_id = ?
            ORDER BY entity_type_id
            """,
            ("minebrain-test",),
        ).fetchall()
        self.assertEqual(result["entity_types_updated"], 2)
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(row["harm_count"] == 0 for row in rows))
        self.assertTrue(all(row["death_count"] == 0 for row in rows))
        # Visible mobs receive safe exposure counts, not harm labels, without
        # explicit damage-source evidence.

        self.assertGreater(result["salience"], 0.65)
        episode_links = self.connection.execute(
            "SELECT COUNT(*) FROM episode_entity_links WHERE agent_id = ?",
            ("minebrain-test",),
        ).fetchone()[0]
        self.assertEqual(episode_links, 0)

    def test_working_memory_is_bounded(self) -> None:
        for sequence in range(40):
            self.memory.observe(
                {"health": 20, "hunger": 20, "nearby_entities": []},
                sequence=sequence,
            )
        self.assertEqual(len(self.memory.working), 16)
        self.assertEqual(self.memory.summary()["working_memory_size"], 16)


if __name__ == "__main__":
    unittest.main()
