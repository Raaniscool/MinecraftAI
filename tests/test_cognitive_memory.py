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
        current = self.observation(731, health=18.0)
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
        current = self.observation(812, health=18.0)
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
