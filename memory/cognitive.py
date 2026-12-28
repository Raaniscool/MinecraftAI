"""Compact, experience-driven working, episodic, and semantic memory.

Entity associations are learned from co-occurrence with observed outcomes. They are
correlations, not proof that a particular entity caused damage. The policy receives
small normalized memory features and remains responsible for choosing actions.
"""
from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
import math
import sqlite3
from typing import Any

MEMORY_SUMMARY_FEATURE_COUNT = 10
MEMORY_ENTITY_TARGET_COUNT = 8
MEMORY_ENTITY_FEATURES_PER_TARGET = 4
MEMORY_FEATURE_COUNT = (
    MEMORY_SUMMARY_FEATURE_COUNT
    + MEMORY_ENTITY_TARGET_COUNT * MEMORY_ENTITY_FEATURES_PER_TARGET
)
WORKING_MEMORY_CAPACITY = 16
RECENT_OUTCOME_CAPACITY = 16
IMPORTANT_EPISODE_LIMIT = 512
IMPORTANT_EPISODE_THRESHOLD = 0.65
PRIOR_ALPHA = 0.5
PRIOR_BETA = 0.5
CONFIDENCE_SCALE = 8.0


def _number(value: Any, default: float = 0.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    value = float(value)
    return value if math.isfinite(value) else default


def _unit(value: float) -> float:
    return max(0.0, min(1.0, float(value)))


def _entity_groups(observation: dict[str, Any]) -> dict[int, dict[str, float]]:
    """Group visible entities by registry ID, without a hardcoded threat catalogue."""
    nearby = observation.get("nearby_entities")
    if not isinstance(nearby, list):
        return {}

    groups: dict[int, dict[str, float]] = {}
    for entity in nearby:
        if not isinstance(entity, dict):
            continue
        # Player entities are not mob threat evidence. Excluding them avoids
        # contaminating learned mob/outcome associations in multiplayer runs.
        if entity.get("type") == "player" or entity.get("username"):
            continue
        raw_id = entity.get("entity_type_id")
        if isinstance(raw_id, bool) or not isinstance(raw_id, int) or raw_id <= 0:
            continue
        distance = max(0.0, _number(entity.get("distance"), 8.0))
        group = groups.setdefault(
            raw_id, {"count": 0.0, "nearest_distance": distance}
        )
        group["count"] += 1.0
        group["nearest_distance"] = min(group["nearest_distance"], distance)
    return groups


class CognitiveMemory:
    """Bounded working set plus persistent semantic links and salient episode references."""

    def __init__(
        self,
        connection: sqlite3.Connection,
        agent_id: str,
        run_id: str,
        *,
        working_capacity: int = WORKING_MEMORY_CAPACITY,
        episode_limit: int = IMPORTANT_EPISODE_LIMIT,
    ) -> None:
        if not isinstance(agent_id, str) or not agent_id.strip():
            raise ValueError("agent_id must be a non-empty string.")
        if not isinstance(run_id, str) or not run_id.strip():
            raise ValueError("run_id must be a non-empty string.")
        self.connection = connection
        self.agent_id = agent_id
        self.run_id = run_id
        self.working: deque[dict[str, Any]] = deque(
            maxlen=max(1, int(working_capacity))
        )
        self.recent_outcomes: deque[int] = deque(maxlen=RECENT_OUTCOME_CAPACITY)
        self.episode_limit = max(1, int(episode_limit))

    def _association(self, entity_type_id: int) -> dict[str, float]:
        row = self.connection.execute(
            """
            SELECT observations, harm_count, health_loss_total, death_count
            FROM entity_associations
            WHERE agent_id = ? AND entity_type_id = ?
            """,
            (self.agent_id, entity_type_id),
        ).fetchone()
        if row is None:
            return {
                "observations": 0.0,
                "harm_count": 0.0,
                "health_loss_total": 0.0,
                "death_count": 0.0,
            }
        return {
            "observations": float(row["observations"]),
            "harm_count": float(row["harm_count"]),
            "health_loss_total": float(row["health_loss_total"]),
            "death_count": float(row["death_count"]),
        }

    def build_context(self, observation: dict[str, Any]) -> dict[str, Any]:
        """Retrieve associations only for currently visible entity types."""
        groups = _entity_groups(observation)
        candidates: list[dict[str, Any]] = []
        risks: list[float] = []
        confidences: list[float] = []
        damage_ratios: list[float] = []
        episode_counts: list[int] = []
        episode_saliences: list[float] = []
        entity_memory_by_id: dict[int, dict[str, float]] = {}
        unknown_count = 0
        working_ids = [
            set(entry.get("entity_type_ids", ())) for entry in self.working
        ]

        for entity_type_id, details in groups.items():
            stats = self._association(entity_type_id)
            exposures = int(stats["observations"])
            if exposures == 0:
                unknown_count += 1

            # Neutral Beta prior: initially uncertain, not pre-labelled safe/dangerous.
            harm_probability = (
                stats["harm_count"] + PRIOR_ALPHA
            ) / (
                stats["observations"] + PRIOR_ALPHA + PRIOR_BETA
            )
            confidence = stats["observations"] / (
                stats["observations"] + CONFIDENCE_SCALE
            )
            novelty = 1.0 - confidence
            salience = _unit(
                confidence * harm_probability + (1.0 - confidence) * novelty
            )
            mean_damage = stats["health_loss_total"] / max(1.0, stats["observations"])
            damage_ratio = _unit(mean_damage / 20.0)
            death_rate = (
                stats["death_count"] / max(1.0, stats["observations"])
            )
            episode_row = self.connection.execute(
                """
                SELECT COUNT(*) AS episode_count,
                       COALESCE(MAX(episode.salience), 0.0) AS episode_salience,
                       COALESCE(MAX(episode.surprise), 0.0) AS episode_surprise
                FROM episode_entity_links AS link
                JOIN important_episodes AS episode
                  ON episode.memory_id = link.memory_id
                WHERE link.agent_id = ? AND link.entity_type_id = ?
                """,
                (self.agent_id, entity_type_id),
            ).fetchone()
            episode_count = int(episode_row["episode_count"])
            episode_salience = _unit(float(episode_row["episode_salience"]))

            entity_memory_by_id[entity_type_id] = {
                "harm_probability": _unit(harm_probability),
                "confidence": _unit(confidence),
                "episode_salience": episode_salience,
                "episode_frequency": _unit(
                    episode_count / (episode_count + 3.0)
                ),
            }
            candidates.append({
                "entity_type_id": entity_type_id,
                "entity_count": int(details["count"]),
                "distance": round(details["nearest_distance"], 3),
                "observations": exposures,
                "harm_probability": round(_unit(harm_probability), 5),
                "death_rate": round(_unit(death_rate), 5),
                "confidence": round(_unit(confidence), 5),
                "salience": round(salience, 5),
                "mean_damage": round(mean_damage, 4),
                "episode_count": episode_count,
                "episode_salience": round(episode_salience, 5),
                "episode_surprise": round(
                    _unit(float(episode_row["episode_surprise"])), 5
                ),
            })
            risks.append(_unit(harm_probability))
            confidences.append(_unit(confidence))
            damage_ratios.append(damage_ratio)
            episode_counts.append(episode_count)
            episode_saliences.append(episode_salience)

        candidates.sort(
            key=lambda item: (
                -item["salience"], item["distance"], item["entity_type_id"]
            )
        )
        recent_harm_rate = (
            sum(self.recent_outcomes) / len(self.recent_outcomes)
            if self.recent_outcomes else 0.0
        )
        recurrence = max(
            (
                sum(1 for ids in working_ids if entity_id in ids)
                / max(1, len(working_ids))
                for entity_id in groups
            ),
            default=0.0,
        )
        features = [
            max((item["salience"] for item in candidates), default=0.0),
            max(risks, default=0.0),
            sum(risks) / len(risks) if risks else 0.0,
            max(confidences, default=0.0),
            unknown_count / len(groups) if groups else 0.0,
            sum(damage_ratios) / len(damage_ratios) if damage_ratios else 0.0,
            _unit(recent_harm_rate),
            _unit(recurrence),
            max(episode_saliences, default=0.0),
            (
                sum(count / (count + 3.0) for count in episode_counts)
                / len(episode_counts)
                if episode_counts else 0.0
            ),
        ]

        # Keep learned semantic and episodic signals aligned with the encoder's
        # nearest-entity slots. Each quadruple is (harm probability, confidence,
        # recalled episode salience, recalled episode frequency).
        nearby = observation.get("nearby_entities")
        if not isinstance(nearby, list):
            nearby = []
        entity_features: list[float] = []
        for entity in nearby[:MEMORY_ENTITY_TARGET_COUNT]:
            if not isinstance(entity, dict):
                entity_features.extend([0.0] * MEMORY_ENTITY_FEATURES_PER_TARGET)
                continue
            entity_type_id = entity.get("entity_type_id")
            if (
                isinstance(entity_type_id, bool)
                or not isinstance(entity_type_id, int)
                or entity_type_id <= 0
            ):
                entity_features.extend([0.0] * MEMORY_ENTITY_FEATURES_PER_TARGET)
                continue
            learned = entity_memory_by_id.get(entity_type_id)
            if learned is None:
                entity_features.extend([0.0] * MEMORY_ENTITY_FEATURES_PER_TARGET)
                continue
            entity_features.extend([
                learned["harm_probability"],
                learned["confidence"],
                learned["episode_salience"],
                learned["episode_frequency"],
            ])
        while len(entity_features) < (
            MEMORY_ENTITY_TARGET_COUNT * MEMORY_ENTITY_FEATURES_PER_TARGET
        ):
            entity_features.extend([0.0] * MEMORY_ENTITY_FEATURES_PER_TARGET)

        # These richer memories remain descriptive side-channel context for
        # diagnostics and later experiments. They are deliberately not appended
        # to PPO's fixed-size feature vector or used to choose actions.
        from memory.agent_transfer import (
            retrieve_transferred_memories,
            retrieve_transferred_semantic_associations,
        )
        from memory.consolidation import retrieve_consolidated_memories
        from memory.semantic import recall_semantic_associations

        consolidated_memories = retrieve_consolidated_memories(
            self.connection, self.agent_id, observation, limit=4
        )
        semantic_associations = recall_semantic_associations(
            self.connection, self.agent_id, observation, limit=8
        )
        transferred_memories = retrieve_transferred_memories(
            self.connection, self.agent_id, observation, limit=4
        )
        transferred_semantic_associations = retrieve_transferred_semantic_associations(
            self.connection, self.agent_id, observation, limit=8
        )

        return {
            "features": [_unit(value) for value in features],
            "entity_features": entity_features,
            "salient_entities": candidates[:5],
            "recalled_episode_count": sum(episode_counts),
            "known_entity_types": len(groups) - unknown_count,
            "unknown_entity_types": unknown_count,
            "working_memory_size": len(self.working),
            "recent_harm_rate": round(_unit(recent_harm_rate), 5),
            "consolidated_memories": consolidated_memories,
            "semantic_associations": semantic_associations,
            "transferred_memories": transferred_memories,
            "transferred_semantic_associations": transferred_semantic_associations,
        }

    def observe(
        self, observation: dict[str, Any], sequence: int | None = None
    ) -> dict[str, Any]:
        """Update bounded short-term memory and retrieve current memory context."""
        context = self.build_context(observation)
        groups = _entity_groups(observation)
        self.working.append({
            "sequence": sequence,
            "entity_type_ids": tuple(sorted(groups)),
            "health": _unit(_number(observation.get("health"), 0.0) / 20.0),
            "hunger": _unit(_number(observation.get("hunger"), 0.0) / 20.0),
        })
        context["working_memory_size"] = len(self.working)
        return context

    def learn_transition(
        self,
        previous: dict[str, Any],
        current: dict[str, Any],
        *,
        reward: float,
        reward_components: dict[str, float],
        done: bool,
        observation_sequence: int,
    ) -> dict[str, Any]:
        """Consolidate verified transition outcomes into compact associations."""
        groups = _entity_groups(previous)
        old_health = _number(previous.get("health"), 0.0)
        new_health = _number(current.get("health"), old_health)
        health_loss = max(0.0, old_health - new_health)
        death = _number(reward_components.get("death"), 0.0) < -0.001
        harmful = health_loss > 0.01 or death
        actual_harm = 1.0 if harmful else 0.0

        prior_predictions: list[float] = []
        unknown_count = 0
        for entity_type_id in groups:
            stats = self._association(entity_type_id)
            if stats["observations"] == 0:
                unknown_count += 1
            prior_predictions.append(
                (stats["harm_count"] + PRIOR_ALPHA)
                / (stats["observations"] + PRIOR_ALPHA + PRIOR_BETA)
            )

        surprise = (
            sum(abs(actual_harm - prediction) for prediction in prior_predictions)
            / len(prior_predictions)
            if prior_predictions else 0.0
        )
        novelty = unknown_count / len(groups) if groups else 0.0
        outcome_strength = _unit(abs(_number(reward)) / 3.0)
        salience = max(
            outcome_strength,
            0.80 * novelty,
            0.75 * surprise,
            0.95 if death else 0.0,
        )
        reason_code = (
            "terminal_death" if death
            else "new_entity_association" if novelty > 0.0
            else "unexpected_outcome" if surprise >= 0.5
            else "notable_outcome"
        )
        now_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
        created_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds")

        with self.connection:
            for entity_type_id in groups:
                self.connection.execute(
                    """
                    INSERT INTO entity_associations(
                        agent_id, entity_type_id, observations, harm_count,
                        health_loss_total, death_count, last_seen_ms
                    ) VALUES (?, ?, 1, ?, ?, ?, ?)
                    ON CONFLICT(agent_id, entity_type_id) DO UPDATE SET
                        observations = observations + 1,
                        harm_count = harm_count + excluded.harm_count,
                        health_loss_total = health_loss_total + excluded.health_loss_total,
                        death_count = death_count + excluded.death_count,
                        last_seen_ms = excluded.last_seen_ms
                    """,
                    (
                        self.agent_id, entity_type_id, 1 if harmful else 0,
                        health_loss, 1 if death else 0, now_ms,
                    ),
                )

            episode_stored = False
            if salience >= IMPORTANT_EPISODE_THRESHOLD:
                cursor = self.connection.execute(
                    """
                    INSERT OR IGNORE INTO important_episodes(
                        agent_id, run_id, sequence, salience, surprise,
                        reason_code, created_at
                    )
                    SELECT agent_id, run_id, sequence, ?, ?, ?, ?
                    FROM records
                    WHERE agent_id = ? AND run_id = ? AND sequence = ?
                    """,
                    (
                        _unit(salience), _unit(surprise), reason_code, created_at,
                        self.agent_id, self.run_id, observation_sequence,
                    ),
                )
                episode_stored = cursor.rowcount > 0

                if episode_stored:
                    episode_id = int(cursor.lastrowid)
                    for entity_type_id in groups:
                        self.connection.execute(
                            """
                            INSERT OR IGNORE INTO episode_entity_links(
                                memory_id, agent_id, entity_type_id
                            ) VALUES (?, ?, ?)
                            """,
                            (episode_id, self.agent_id, entity_type_id),
                        )
                    self.connection.execute(
                        """
                        DELETE FROM important_episodes
                        WHERE memory_id IN (
                            SELECT memory_id FROM important_episodes
                            WHERE agent_id = ?
                            ORDER BY salience DESC, memory_id DESC
                            LIMIT -1 OFFSET ?
                        )
                        """,
                        (self.agent_id, self.episode_limit),
                    )

        self.recent_outcomes.append(1 if harmful else 0)
        return {
            "entity_types_updated": len(groups),
            "harm_observed": harmful,
            "death_observed": death,
            "surprise": round(_unit(surprise), 5),
            "novelty": round(_unit(novelty), 5),
            "salience": round(_unit(salience), 5),
            "episode_stored": episode_stored,
            "reason_code": reason_code,
        }

    def summary(self) -> dict[str, int | float]:
        association_count = self.connection.execute(
            "SELECT COUNT(*) FROM entity_associations WHERE agent_id = ?",
            (self.agent_id,),
        ).fetchone()[0]
        episode_count = self.connection.execute(
            "SELECT COUNT(*) FROM important_episodes WHERE agent_id = ?",
            (self.agent_id,),
        ).fetchone()[0]
        return {
            "working_memory_size": len(self.working),
            "recent_outcome_count": len(self.recent_outcomes),
            "learned_entity_associations": int(association_count),
            "important_episode_references": int(episode_count),
        }
