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
DEATH_CREDIT_WINDOW = 8
DAMAGE_SOURCE_EVENT_CAPACITY = 128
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


def _concept_token(value: Any) -> str | None:
    """Normalize a sensed label into a bounded, stable concept token."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        if not math.isfinite(float(value)):
            return None
        raw = str(int(value)) if float(value).is_integer() else str(value)
    elif isinstance(value, str):
        raw = value.strip().lower()
    else:
        return None
    token = "".join(
        char if char.isalnum() or char in "_-." else "_"
        for char in raw
    ).strip("_")
    if not token or token in {"unknown", "none", "null"}:
        return None
    return token[:72]


def _risk_concepts(
    observation: dict[str, Any], *, include_entity_cues: bool = True
) -> list[str]:
    """Return observed context cues; these are predictive associations, not causes."""
    concepts: set[str] = set()
    environment = observation.get("environment")
    if not isinstance(environment, dict):
        environment = {}

    for field in ("block_below", "dimension", "biome", "weather"):
        token = _concept_token(environment.get(field))
        if token is not None:
            concepts.add(f"environment:{field}:{token}")

    if environment.get("is_day") is True:
        concepts.add("environment:time_of_day:day")
    elif environment.get("is_day") is False:
        concepts.add("environment:time_of_day:night")

    health = _finite_number(observation.get("health"))
    hunger = _finite_number(observation.get("hunger"))
    if health is not None and health <= 10.0:
        concepts.add("state:low_health")
    if hunger is not None and hunger <= 6.0:
        concepts.add("state:low_hunger")

    # Explicit damage-source cues come from Mineflayer events, not proximity.
    damage_sources = observation.get("recent_damage_sources")
    if isinstance(damage_sources, list):
        for source in damage_sources:
            if not isinstance(source, dict):
                continue
            # A damage-source cue comes from the body's explicit entityHurt
            # event, not merely from an entity being nearby. Player sources
            # are kept out of learned mob-risk associations.
            if source.get("type") == "player" or source.get("username"):
                continue
            source_name = _concept_token(source.get("name"))
            if source_name is not None:
                concepts.add(f"damage_source:{source_name}")

    # Status effects are observed state, not pre-labelled as harmful.
    # Their association changes only after observed negative or safe outcomes.
    status_effects = observation.get("status_effects")
    if isinstance(status_effects, list):
        for effect in status_effects:
            if not isinstance(effect, dict):
                continue
            name = _concept_token(effect.get("name"))
            effect_id = _finite_number(effect.get("id"))
            label = name or (
                f"id_{int(effect_id)}"
                if effect_id is not None and effect_id >= 0
                else None
            )
            if label is not None:
                concepts.add(f"status_effect:{label}")

    inventory = observation.get("inventory")
    if isinstance(inventory, dict):
        slots = inventory.get("slots")
        if isinstance(slots, list):
            food_available = any(
                isinstance(entry, dict)
                and isinstance(entry.get("item"), dict)
                and entry["item"].get("is_food") is True
                and _finite_number(entry["item"].get("count")) not in (None, 0.0)
                for entry in slots
            )
            concepts.add(
                "inventory:food_available:true"
                if food_available else "inventory:food_available:false"
            )

        equipment = inventory.get("equipment")
        if isinstance(equipment, dict):
            armor_slots = ("helmet", "chestplate", "leggings", "boots")
            known_armor_slots = [slot for slot in armor_slots if slot in equipment]
            if known_armor_slots:
                armor_count = sum(
                    1 for slot in known_armor_slots
                    if isinstance(equipment.get(slot), dict)
                )
                concepts.add(
                    f"equipment:armor_coverage:{armor_count}_of_{len(known_armor_slots)}"
                )

            for slot in (
                "helmet", "chestplate", "leggings", "boots", "main_hand", "offhand"
            ):
                if slot not in equipment:
                    continue
                item = equipment.get(slot)
                if not isinstance(item, dict):
                    continue
                item_name = _concept_token(item.get("name"))
                if item_name is not None:
                    concepts.add(f"equipment:{slot}:{item_name}")
                max_durability = _finite_number(item.get("max_durability"))
                durability_used = _finite_number(item.get("durability_used"))
                if (
                    max_durability is not None and max_durability > 0.0
                    and durability_used is not None
                ):
                    wear_fraction = max(0.0, durability_used) / max_durability
                    wear_band = "high" if wear_fraction >= 0.75 else "normal"
                    concepts.add(f"equipment:{slot}:wear:{wear_band}")

    # Only add an individual mob cue when one distinct entity type is present.
    # With several types nearby, the transition cannot fairly identify which
    # one mattered; the episode still preserves the full co-occurring context.
    groups = _entity_groups(observation)
    if include_entity_cues and len(groups) == 1:
        nearby = observation.get("nearby_entities")
        if isinstance(nearby, list):
            target_id = next(iter(groups))
            names = [
                _concept_token(entity.get("name"))
                for entity in nearby
                if isinstance(entity, dict)
                and entity.get("entity_type_id") == target_id
                and entity.get("type") != "player"
                and not entity.get("username")
            ]
            name = next((item for item in names if item is not None), None)
            concepts.add(
                f"entity:{name}" if name is not None
                else f"entity:registry_id:{target_id}"
            )

    return sorted(concepts)[:24]


def _damage_source_records(
    observation: dict[str, Any], *, max_age_ms: int | None = 1500
) -> list[dict[str, Any]]:
    """Return recent, explicit damage-source records with usable identities."""
    sources = observation.get("recent_damage_sources")
    if not isinstance(sources, list):
        return []
    records: list[dict[str, Any]] = []
    for source in sources:
        if not isinstance(source, dict):
            continue
        if source.get("type") == "player" or source.get("username"):
            continue
        age = _finite_number(source.get("age_ms"))
        if (
            max_age_ms is not None
            and age is not None
            and age > max_age_ms
        ):
            continue
        name = _concept_token(source.get("name"))
        if name is None:
            continue
        raw_id = source.get("entity_type_id")
        entity_type_id = (
            raw_id
            if not isinstance(raw_id, bool)
            and isinstance(raw_id, int)
            and raw_id > 0
            else None
        )
        observed_at = _finite_number(source.get("observed_at_ms"))
        event_key = (
            f"{int(observed_at)}:{name}:{entity_type_id or 0}"
            if observed_at is not None and observed_at >= 0
            else None
        )
        records.append({
            "name": name,
            "type": source.get("type"),
            "entity_type_id": entity_type_id,
            "event_key": event_key,
        })
    return records[:DAMAGE_SOURCE_EVENT_CAPACITY]


def _finite_number(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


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
        self.seen_damage_source_events: deque[str] = deque(
            maxlen=DAMAGE_SOURCE_EVENT_CAPACITY
        )
        self.seen_damage_source_event_keys: set[str] = set()
        self.episode_limit = max(1, int(episode_limit))
        # Additive NEL storage keeps existing databases and policy checkpoints
        # readable. Evidence remains observational, never a hard-coded label.
        with self.connection:
            self.connection.execute(
                """
                CREATE TABLE IF NOT EXISTS nel_concept_associations (
                    agent_id TEXT NOT NULL,
                    concept_key TEXT NOT NULL CHECK(length(concept_key) <= 128),
                    observations INTEGER NOT NULL DEFAULT 0 CHECK(observations >= 0),
                    negative_count INTEGER NOT NULL DEFAULT 0
                        CHECK(negative_count >= 0 AND negative_count <= observations),
                    health_loss_total REAL NOT NULL DEFAULT 0.0
                        CHECK(health_loss_total >= 0.0),
                    death_count INTEGER NOT NULL DEFAULT 0
                        CHECK(death_count >= 0 AND death_count <= negative_count),
                    last_seen_ms INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(agent_id, concept_key),
                    FOREIGN KEY(agent_id) REFERENCES agents(agent_id)
                )
                """
            )
            self.connection.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_nel_concepts_agent
                ON nel_concept_associations(agent_id, observations DESC)
                """
            )

    def _damage_source_evidence(
        self,
        observation: dict[str, Any],
        *,
        max_age_ms: int | None,
        deduplicate: bool,
    ) -> tuple[set[int], set[str]]:
        """Return fresh damage-source concepts and mob IDs.

        A repeated observation of the same Mineflayer damage event is counted
        only once for ordinary transitions. Explicit death can reuse a recent
        source as separate terminal evidence.
        """
        entity_ids: set[int] = set()
        concepts: set[str] = set()
        for source in _damage_source_records(
            observation, max_age_ms=max_age_ms
        ):
            event_key = source["event_key"]
            if (
                deduplicate
                and event_key is not None
                and event_key in self.seen_damage_source_event_keys
            ):
                continue

            if deduplicate and event_key is not None:
                if len(self.seen_damage_source_events) >= DAMAGE_SOURCE_EVENT_CAPACITY:
                    oldest = self.seen_damage_source_events.popleft()
                    self.seen_damage_source_event_keys.discard(oldest)
                self.seen_damage_source_events.append(event_key)
                self.seen_damage_source_event_keys.add(event_key)

            concepts.add(f"damage_source:{source['name']}")
            # The registry lookup in the body already identifies this as an
            # entity. Mineflayer may report source.type as "unknown" for a valid
            # registry entity, so do not discard its ID unless it is a player.
            if (
                source["type"] != "player"
                and source["entity_type_id"] is not None
            ):
                entity_ids.add(source["entity_type_id"])

        return entity_ids, concepts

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

    def _nel_association(self, concept_key: str) -> dict[str, float]:
        row = self.connection.execute(
            """
            SELECT observations, negative_count, health_loss_total, death_count
            FROM nel_concept_associations
            WHERE agent_id = ? AND concept_key = ?
            """,
            (self.agent_id, concept_key),
        ).fetchone()
        if row is None:
            return {
                "observations": 0.0,
                "negative_count": 0.0,
                "health_loss_total": 0.0,
                "death_count": 0.0,
            }
        return {
            "observations": float(row["observations"]),
            "negative_count": float(row["negative_count"]),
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
        nel_candidates: list[dict[str, Any]] = []
        for concept_key in _risk_concepts(observation):
            stats = self._nel_association(concept_key)
            support = int(stats["observations"])
            if support <= 0:
                continue
            probability = (
                stats["negative_count"] + PRIOR_ALPHA
            ) / (
                support + PRIOR_ALPHA + PRIOR_BETA
            )
            confidence = support / (support + CONFIDENCE_SCALE)
            death_rate = stats["death_count"] / max(1.0, support)
            damage_ratio = _unit(
                stats["health_loss_total"] / max(20.0 * support, 1.0)
            )
            risk_signal = _unit(
                (probability + 0.5 * death_rate) * confidence
            )
            nel_candidates.append({
                "concept_key": concept_key,
                "observations": support,
                "negative_count": int(stats["negative_count"]),
                "death_count": int(stats["death_count"]),
                "negative_probability": round(_unit(probability), 5),
                "death_rate": round(_unit(death_rate), 5),
                "confidence": round(_unit(confidence), 5),
                "risk_signal": round(risk_signal, 5),
                "mean_health_loss": round(
                    stats["health_loss_total"] / max(1.0, support), 4
                ),
                "evidence_basis": "observed_context_outcome_co_occurrence",
                "causal_claim_allowed": False,
            })
        nel_candidates.sort(
            key=lambda item: (
                -item["risk_signal"], -item["observations"], item["concept_key"]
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
        combined_risks = risks + [
            float(item["risk_signal"]) for item in nel_candidates
        ]
        combined_confidences = confidences + [
            float(item["confidence"]) for item in nel_candidates
        ]
        combined_damage = damage_ratios + [
            _unit(float(item["mean_health_loss"]) / 20.0)
            for item in nel_candidates
        ]
        features = [
            max(
                [item["salience"] for item in candidates]
                + [float(item["risk_signal"]) for item in nel_candidates],
                default=0.0,
            ),
            max(combined_risks, default=0.0),
            sum(combined_risks) / len(combined_risks) if combined_risks else 0.0,
            max(combined_confidences, default=0.0),
            unknown_count / len(groups) if groups else 0.0,
            sum(combined_damage) / len(combined_damage) if combined_damage else 0.0,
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

        death_stats = self._nel_association("outcome:death")
        death_experience = {
            "observed_deaths": int(death_stats["death_count"]),
            "death_is_negative": death_stats["death_count"] > 0,
            "evidence_basis": "explicit_terminal_death_event",
        }

        return {
            "features": [_unit(value) for value in features],
            "entity_features": entity_features,
            "salient_entities": candidates[:5],
            "recalled_episode_count": sum(episode_counts),
            "known_entity_types": len(groups) - unknown_count,
            "unknown_entity_types": unknown_count,
            "working_memory_size": len(self.working),
            "recent_harm_rate": round(_unit(recent_harm_rate), 5),
            "negative_experience": {
                "observed_concepts": nel_candidates[:8],
                "evidence_basis": "observed_context_outcome_co_occurrence",
                "causal_claim_allowed": False,
            },
            "death_experience": death_experience,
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
            # Keep compact non-entity cues for temporal death credit.
            # Mob harm attribution is derived separately from explicit damage
            # source events, never from the nearby-entity list.
            "risk_concepts": tuple(
                _risk_concepts(observation, include_entity_cues=False)
            ),
        })
        context["working_memory_size"] = len(self.working)
        return context

    def refresh_latest_observation(self, observation: dict[str, Any]) -> dict[str, Any]:
        """Refresh the last working-memory frame with terminal sensor details."""
        if not self.working:
            return self.observe(observation)

        groups = _entity_groups(observation)
        latest_sequence = self.working[-1].get("sequence")
        self.working[-1] = {
            "sequence": latest_sequence,
            "entity_type_ids": tuple(sorted(groups)),
            "health": _unit(_number(observation.get("health"), 0.0) / 20.0),
            "hunger": _unit(_number(observation.get("hunger"), 0.0) / 20.0),
            "risk_concepts": tuple(
                _risk_concepts(observation, include_entity_cues=False)
            ),
        }
        context = self.build_context(observation)
        context["working_memory_size"] = len(self.working)
        return context

    def _death_credit_concepts(self) -> list[str]:
        """Return final or repeatedly observed cues from the short pre-death window."""
        recent = list(self.working)[-DEATH_CREDIT_WINDOW:]
        if not recent:
            return []

        counts: dict[str, int] = {}
        for entry in recent:
            cues = entry.get("risk_concepts", ())
            if not isinstance(cues, (tuple, list, set)):
                continue
            for cue in set(cues):
                if isinstance(cue, str) and cue:
                    counts[cue] = counts.get(cue, 0) + 1

        final_cues = set(recent[-1].get("risk_concepts", ()))
        # A cue can receive death credit if it was present at the final
        # observation, or if it persisted across multiple recent observations.
        return sorted(
            cue for cue, count in counts.items()
            if count >= 2 or cue in final_cues
        )

    def learn_transition(
        self,
        previous: dict[str, Any],
        current: dict[str, Any],
        *,
        reward: float,
        reward_components: dict[str, float],
        done: bool,
        observation_sequence: int,
        policy_action_attempted: bool = True,
    ) -> dict[str, Any]:
        """Learn context outcomes; mob links require explicit damage-source evidence.

        policy_action_attempted is retained as validated transition provenance;
        observed damage-source evidence, not the selected action or proximity,
        determines entity attribution.
        """
        if not isinstance(policy_action_attempted, bool):
            raise ValueError("policy_action_attempted must be a boolean.")
        groups = _entity_groups(previous)
        current_groups = _entity_groups(current)
        old_health = _number(previous.get("health"), 0.0)
        new_health = _number(current.get("health"), old_health)
        health_loss = max(0.0, old_health - new_health)
        death = _number(reward_components.get("death"), 0.0) < -0.001
        # A damage-source event itself is evidence of a hit, even if the health
        # packet changed just before/after the observation boundary. Ordinary
        # transitions consume each event once; death may reuse it as terminal
        # evidence from the final body snapshot.
        # The current frame is the newly arrived observation for an ordinary
        # transition, and the merged final sensor snapshot for an explicit death.
        source_observation = current
        source_age_limit = 6000 if death else 1500
        damage_source_ids, damage_source_concepts = self._damage_source_evidence(
            source_observation,
            max_age_ms=source_age_limit,
            deduplicate=not death,
        )
        # Low health/hunger are states, not new harmful events. A health
        # drop without an identified source is a real negative outcome, but it
        # does not justify blaming every simultaneously visible context cue.
        harmful = (
            health_loss > 0.01
            or death
            or bool(damage_source_concepts)
        )
        actual_harm = 1.0 if harmful else 0.0

        # Nearby entities receive exposure counts, not blame. Only mobs
        # explicitly identified by the damage event receive a negative update.
        # Explicit damage-source identities must survive the context cap.
        # Fill the remaining slots with visible entities as exposure-only context;
        # proximity alone must never grant harm/death credit.
        visible_entity_ids = set(groups) | set(current_groups)
        non_source_entity_ids = sorted(visible_entity_ids - damage_source_ids)
        selected_entity_ids = (
            set(damage_source_ids)
            | set(non_source_entity_ids[:max(0, 8 - len(damage_source_ids))])
        )
        observed_entity_ids = tuple(sorted(selected_entity_ids))
        context_concept_set = {
            cue for cue in _risk_concepts(previous, include_entity_cues=False)
            if not cue.startswith("damage_source:")
        }
        current_concepts = [
            cue for cue in _risk_concepts(current, include_entity_cues=False)
            if not cue.startswith("damage_source:")
        ]
        context_concept_set.update(damage_source_concepts)
        if harmful and not death:
            # The post-transition frame may contain the newly entered hazard or
            # effect that coincided with the damage. Include it for this outcome.
            context_concept_set.update(current_concepts)
        death_credit_concepts: list[str] = []
        if death:
            death_credit_concepts = self._death_credit_concepts()
            context_concept_set.update(death_credit_concepts)
            # Store an explicit, durable marker for the observed terminal event.
            # It is never inferred from a disconnect, kick, or ordinary run end.
            context_concept_set.add("outcome:death")
        context_concepts_updated = len(context_concept_set)
        context_concepts = sorted(context_concept_set)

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
        for concept_key in context_concepts:
            stats = self._nel_association(concept_key)
            if stats["observations"] == 0:
                prior_predictions.append(0.5)
            else:
                prior_predictions.append(
                    (stats["negative_count"] + PRIOR_ALPHA)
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
            0.70 if health_loss > 0.01 else 0.0,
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
        death_credit_window_observations = (
            min(len(self.working), DEATH_CREDIT_WINDOW) if death else 0
        )
        attributable_entity_ids = tuple(sorted(damage_source_ids))

        with self.connection:
            for entity_type_id in observed_entity_ids:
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
                        self.agent_id, entity_type_id,
                        1 if entity_type_id in damage_source_ids and harmful else 0,
                        health_loss if entity_type_id in damage_source_ids else 0.0,
                        1 if death and entity_type_id in damage_source_ids else 0,
                        now_ms,
                    ),
                )

            for concept_key in context_concepts:
                self.connection.execute(
                    """
                    INSERT INTO nel_concept_associations(
                        agent_id, concept_key, observations, negative_count,
                        health_loss_total, death_count, last_seen_ms
                    ) VALUES (?, ?, 1, ?, ?, ?, ?)
                    ON CONFLICT(agent_id, concept_key) DO UPDATE SET
                        observations = observations + 1,
                        negative_count = negative_count + excluded.negative_count,
                        health_loss_total = health_loss_total + excluded.health_loss_total,
                        death_count = death_count + excluded.death_count,
                        last_seen_ms = excluded.last_seen_ms
                    """,
                    (
                        self.agent_id,
                        concept_key,
                        1 if (
                            concept_key in damage_source_concepts
                            or concept_key == "outcome:death"
                        ) else 0,
                        health_loss if concept_key in damage_source_concepts else 0.0,
                        1 if (
                            death and (
                                concept_key in damage_source_concepts
                                or concept_key == "outcome:death"
                            )
                        ) else 0,
                        now_ms,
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
                    attributable_entities = attributable_entity_ids
                    for entity_type_id in attributable_entities:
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
        if death:
            # Start a clean short-term context for the next life. Persistent
            # death and risk associations remain in SQLite.
            self.working.clear()
        return {
            "entity_types_updated": len(observed_entity_ids),
            "context_concepts_updated": context_concepts_updated,
            "death_credit_concepts": death_credit_concepts[:8],
            "death_credit_window_observations": death_credit_window_observations,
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
        nel_count = self.connection.execute(
            "SELECT COUNT(*) FROM nel_concept_associations WHERE agent_id = ?",
            (self.agent_id,),
        ).fetchone()[0]
        return {
            "working_memory_size": len(self.working),
            "recent_outcome_count": len(self.recent_outcomes),
            "learned_entity_associations": int(association_count),
            "important_episode_references": int(episode_count),
            "learned_nel_concepts": int(nel_count),
        }
