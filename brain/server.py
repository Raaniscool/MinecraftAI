"""Local TCP server that records experience and runs MINEBRAIN's PPO policy."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import logging
import socketserver
import sqlite3
import threading
from pathlib import Path
from typing import Any

from .actions import ACTION_NAMES
from .agent import BrainAgent, DEFAULT_TRAINED_CHECKPOINT_PATH
from .cognitive_runtime import CognitiveRuntime
from .encoder import OBSERVATION_SCHEMA_VERSION, OBSERVATION_SIZE
from .rewards import ExplorationReward
from memory.cognitive import CognitiveMemory
from memory.store import (
    DEFAULT_DB_PATH,
    open_database,
    record_decision,
    record_message,
    record_training_update,
    record_transition,
)

HOST = "127.0.0.1"
DEFAULT_PORT = 8765
MAX_LINE_BYTES = 1_048_576


def _build_cognition_payload(
    observation: dict[str, Any],
    memory_context: dict[str, Any],
    selected_prediction: dict[str, Any] | None,
) -> dict[str, Any]:
    """Build additive cognitive diagnostics without changing policy inputs."""
    if not isinstance(observation, dict):
        observation = {}
    if not isinstance(memory_context, dict):
        memory_context = {}
    return {
        "motivation": observation.get("cognitive_signals", {}),
        "selected_action_prediction": selected_prediction,
        "memory": {
            "negative_experience": memory_context.get("negative_experience", {
                "observed_concepts": [],
                "evidence_basis": "observed_context_outcome_co_occurrence",
                "causal_claim_allowed": False,
            }),
            "death_experience": memory_context.get("death_experience", {
                "observed_deaths": 0,
                "death_is_negative": False,
                "evidence_basis": "explicit_terminal_death_event",
            }),
            "consolidated_memories": memory_context.get("consolidated_memories", []),
            "semantic_associations": memory_context.get("semantic_associations", []),
            "transferred_memories": memory_context.get("transferred_memories", []),
            "transferred_semantic_associations": memory_context.get(
                "transferred_semantic_associations", []
            ),
        },
    }


NON_EXECUTION_EVENTS = frozenset({
    "safety_override",
    "control_override",
    "action_rejected",
    "movement_action_rejected",
})


def _policy_transition_is_trainable(
    pending: dict[str, Any] | None,
    policy_action_attempted: bool,
) -> bool:
    """PPO may train only on a valid, undisrupted transition that was dispatched."""
    return (
        isinstance(pending, dict)
        and policy_action_attempted is True
        and pending.get("policy_trainable") is True
    )


def _mark_run_interrupted(
    connection: sqlite3.Connection,
    agent_id: str,
    run_id: str,
) -> bool:
    """Close an active run with explicit interruption provenance after body EOF."""
    row = connection.execute(
        "SELECT status FROM runs WHERE agent_id = ? AND run_id = ?",
        (agent_id, run_id),
    ).fetchone()
    if row is None or row["status"] != "active":
        return False
    sequence = int(connection.execute(
        """
        SELECT COALESCE(MAX(sequence), 0) + 1
        FROM records WHERE agent_id = ? AND run_id = ?
        """,
        (agent_id, run_id),
    ).fetchone()[0])
    sent_at_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    record_message(connection, {
        "protocol_version": 1,
        "message_type": "event",
        "agent_id": agent_id,
        "run_id": run_id,
        "sequence": sequence,
        "sent_at_ms": sent_at_ms,
        "payload": {
            "event_type": "run_ended",
            "reason": "body_connection_closed_without_run_ended",
            "interrupted": True,
        },
    })
    return True


def _finalize_disconnected_policy_rollout(
    agent: Any,
    pending: dict[str, Any] | None,
) -> dict[str, Any]:
    """Close GAE at a body-connection boundary and discard undersized batches."""
    boundary_marked = agent.mark_rollout_boundary()
    metrics = agent.flush_rollout(minimum_size=2)
    discarded = 0
    if metrics is None:
        discarded = agent.discard_partial_rollout()
    return {
        "pending_action_censored": isinstance(pending, dict),
        "boundary_marked": bool(boundary_marked),
        "discarded_samples": int(discarded),
        "rollout_flushed": metrics is not None,
    }


def _merge_death_context(
    observation: dict[str, Any],
    payload: dict[str, Any],
) -> dict[str, Any]:
    """Merge latest body sensors into the last valid frame for a death outcome."""
    merged = dict(observation) if isinstance(observation, dict) else {}
    context = payload.get("death_context") if isinstance(payload, dict) else None
    if not isinstance(context, dict):
        return merged
    for key in ("environment", "status_effects", "recent_damage_sources"):
        value = context.get(key)
        if key == "environment" and isinstance(value, dict):
            merged[key] = value
        elif key in ("status_effects", "recent_damage_sources") and isinstance(value, list):
            merged[key] = value
    return merged


def _terminal_event_has_observed_outcome(event_name: str) -> bool:
    """Only explicit death events provide an observed terminal transition."""
    return event_name == "death"


def _policy_transition_has_observed_outcome(
    pending: dict[str, Any] | None,
) -> bool:
    """Return true only when an attempted action has an uncensored next outcome."""
    return (
        isinstance(pending, dict)
        and pending.get("policy_action_attempted") is True
        and pending.get("policy_outcome_observed", True) is not False
    )


def _record_policy_override_evidence(
    pending: dict[str, Any] | None,
    event_name: str,
    payload: dict[str, Any],
) -> bool:
    """Exclude PPO training on an override without erasing prior attempt evidence."""
    if (
        not isinstance(pending, dict)
        or event_name not in NON_EXECUTION_EVENTS
        or not isinstance(payload, dict)
    ):
        return False
    sequence = payload.get("observation_sequence")
    if (
        isinstance(sequence, bool)
        or not isinstance(sequence, int)
        or sequence != pending.get("observation_sequence")
    ):
        return False

    # An override before dispatch proves the policy action was never attempted.
    # An override after dispatch only truncates/changes the action outcome; keep
    # that partial experience for the empirical world model, but not PPO.
    if pending.get("policy_action_attempted") is not True:
        pending["policy_action_attempted"] = False
    # Once another controller intervenes, the next observation may include that
    # controller's actions. The attempt remains recorded, but without a snapshot
    # captured at the interruption point its outcome is censored for prediction.
    pending["policy_outcome_observed"] = False
    pending["policy_trainable"] = False
    return True


def _record_policy_execution_evidence(
    pending: dict[str, Any] | None,
    event_name: str,
    payload: dict[str, Any],
) -> bool:
    """Record explicit body evidence for the currently pending policy action."""
    if not isinstance(pending, dict) or not isinstance(payload, dict):
        return False
    sequence = payload.get("observation_sequence")
    if (
        isinstance(sequence, bool)
        or not isinstance(sequence, int)
        or sequence != pending.get("observation_sequence")
        or payload.get("action_name") != pending.get("action_name")
    ):
        return False

    if event_name == "neural_action_attempted":
        if payload.get("source") != "neural_policy" or payload.get("attempted") is not True:
            return False
        pending["policy_action_attempted"] = True
        return True

    if event_name == "neural_action_outcome":
        if payload.get("source") != "neural_policy":
            return False
        attempted = payload.get("attempted")
        if isinstance(attempted, bool):
            pending["policy_action_attempted"] = attempted
            return True
        # Legacy positive events predate the attempted/success split.
        if payload.get("success") is True:
            pending["policy_action_attempted"] = True
            return True
        return False

    if event_name == "action_applied":
        # A generic action_applied event may originate from a user command or
        # another controller. Only count it when the body explicitly identifies
        # the selected policy action and confirms that no controller overrode it.
        policy_identity_matches = (
            payload.get("source") == "neural_policy"
            and payload.get("policy_action_name") == pending.get("action_name")
            and payload.get("safety_overridden") is False
        )
        if not policy_identity_matches:
            return False
        attempted = payload.get("attempted")
        if isinstance(attempted, bool):
            pending["policy_action_attempted"] = attempted
            return True
        # Legacy success-only telemetry can confirm positive execution.
        if payload.get("success") is True or payload.get("success") is None:
            pending["policy_action_attempted"] = True
            return True
    return False


class BrainRequestHandler(socketserver.StreamRequestHandler):
    server: "BrainServer"

    def _reply(self, response: dict[str, Any]) -> None:
        encoded = json.dumps(response, separators=(",", ":"), allow_nan=False)
        self.wfile.write((encoded + "\n").encode("utf-8"))
        self.wfile.flush()

    def _save_update(
        self,
        connection: sqlite3.Connection,
        agent_id: str,
        run_id: str,
        metrics: dict[str, float] | None,
    ) -> None:
        if metrics is None:
            return
        update_id = record_training_update(
            connection,
            agent_id=agent_id,
            run_id=run_id,
            metrics=metrics,
        )
        logging.info(
            "PPO update %s | steps=%s | batch=%s | mean_reward=%.4f | "
            "policy_loss=%.4f | value_loss=%.4f",
            int(metrics["update_count"]),
            int(metrics["total_timesteps"]),
            int(metrics["batch_size"]),
            metrics["reward_mean"],
            metrics["policy_loss"],
            metrics["value_loss"],
        )

    def _finish_transition(
        self,
        connection: sqlite3.Connection,
        pending: dict[str, Any],
        *,
        agent_id: str,
        run_id: str,
        next_observation: dict[str, Any],
        next_observation_sequence: int | None,
        reward: float,
        reward_components: dict[str, float],
        done: bool,
        cognitive: CognitiveMemory,
        cognitive_runtime: CognitiveRuntime,
        policy_action_attempted: bool,
        death_observed: bool = False,
    ) -> None:
        record_transition(
            connection,
            agent_id=agent_id,
            run_id=run_id,
            observation_sequence=pending["observation_sequence"],
            next_observation_sequence=next_observation_sequence,
            action_index=pending["action_index"],
            action_name=pending["action_name"],
            action_parameters=pending["action_parameters"],
            old_log_probability=pending["old_log_probability"],
            value_estimate=pending["value_estimate"],
            reward=reward,
            reward_components=reward_components,
            done=done,
        )
        memory_update = cognitive.learn_transition(
            pending["observation"],
            next_observation,
            reward=reward,
            reward_components=reward_components,
            done=done,
            observation_sequence=pending["observation_sequence"],
            policy_action_attempted=policy_action_attempted,
        )
        # A terminal transition may have no subsequent observation record.
        # Do not feed the previous observation back as if it were unchanged state.
        runtime_next_observation = (
            next_observation if next_observation_sequence is not None else {}
        )
        runtime_update = cognitive_runtime.complete_transition(
            connection,
            pending["observation"],
            pending["action_name"],
            runtime_next_observation,
            reward=reward,
            policy_action_attempted=policy_action_attempted,
            death_observed=death_observed,
            prediction=pending.get("predicted_outcome"),
        )
        if runtime_update["world_model_updated"]:
            logging.info(
                "World model updated | action=%s | prediction_error=%s",
                pending["action_name"],
                runtime_update["prediction_error"],
            )
        if memory_update["episode_stored"]:
            logging.info(
                "Memory consolidated | reason=%s | salience=%.3f | surprise=%.3f",
                memory_update["reason_code"],
                memory_update["salience"],
                memory_update["surprise"],
            )

        if next_observation_sequence is not None:
            next_observation["memory_context"] = cognitive.observe(
                next_observation, next_observation_sequence
            )
            next_observation["cognitive_signals"] = cognitive_runtime.observe(
                connection, next_observation
            )

        metrics = None
        if _policy_transition_is_trainable(pending, policy_action_attempted):
            metrics = self.server.agent.add_transition(
                {
                    "observation": pending["observation"],
                    "action_index": pending["action_index"],
                    "action_parameters": pending["action_parameters"],
                    "old_log_probability": pending["old_log_probability"],
                    "value_estimate": pending["value_estimate"],
                    "reward": reward,
                    "next_observation": next_observation,
                    "done": done,
                }
            )
        else:
            logging.info(
                "Transition persisted but excluded from PPO because policy action "
                "%s was not dispatched or the transition was overridden.",
                pending["action_name"],
            )
        self._save_update(connection, agent_id, run_id, metrics)
        logging.info(
            "Transition saved | action=%s | reward=%.4f | done=%s",
            pending["action_name"],
            reward,
            done,
        )

    def handle(self) -> None:
        peer = self.client_address
        logging.info("Body connected from %s", peer)
        connection = open_database(self.server.database_path)
        reward_tracker = ExplorationReward(
            discovery_reward=self.server.discovery_reward
        )
        pending_holder: list[dict[str, Any] | None] = [None]
        cognitive_holder: list[CognitiveMemory | None] = [None]

        try:
            while True:
                raw_line = self.rfile.readline(MAX_LINE_BYTES + 1)
                if not raw_line:
                    break

                if len(raw_line) > MAX_LINE_BYTES:
                    self._reply(
                        {
                            "ok": False,
                            "error": "Message exceeds the 1 MiB size limit.",
                        }
                    )
                    logging.warning("Rejected oversized message from %s", peer)
                    break

                try:
                    message = json.loads(raw_line.decode("utf-8"))
                    with self.server.agent_lock:
                        self._handle_message(
                            connection,
                            message,
                            reward_tracker,
                            pending_holder=pending_holder,
                            cognitive_holder=cognitive_holder,
                        )
                except (
                    UnicodeDecodeError,
                    json.JSONDecodeError,
                    KeyError,
                    TypeError,
                    ValueError,
                    RuntimeError,
                    OSError,
                    sqlite3.Error,
                ) as error:
                    self._reply({"ok": False, "error": str(error)})
                    logging.warning("Rejected message from %s: %s", peer, error)
        finally:
            try:
                with self.server.agent_lock:
                    abandoned_pending = pending_holder[0]
                    pending_holder[0] = None
                    if abandoned_pending is not None:
                        logging.warning(
                            "Body disconnected with pending policy action %s; "
                            "its unobserved outcome was censored.",
                            abandoned_pending.get("action_name", "unknown"),
                        )
                    rollout_result = _finalize_disconnected_policy_rollout(
                        self.server.agent, abandoned_pending
                    )
                    if cognitive_holder[0] is not None:
                        run_closed = _mark_run_interrupted(
                            connection,
                            cognitive_holder[0].agent_id,
                            cognitive_holder[0].run_id,
                        )
                        if run_closed:
                            logging.warning(
                                "Marked body run %s/%s as interrupted after its "
                                "connection closed without run_ended.",
                                cognitive_holder[0].agent_id,
                                cognitive_holder[0].run_id,
                            )
                    if rollout_result["discarded_samples"]:
                        logging.warning(
                            "Discarded %s undersized PPO sample(s) at body "
                            "disconnect; GAE was not allowed to cross the run boundary.",
                            rollout_result["discarded_samples"],
                        )
            except Exception:
                logging.exception("Failed to finalize PPO rollout after body disconnect")
            if cognitive_holder[0] is not None:
                try:
                    self.server.flush_agent_cognitive_state(
                        connection, cognitive_holder[0].agent_id
                    )
                except Exception:
                    logging.exception(
                        "Failed to flush cognitive snapshots after body disconnect"
                    )
            connection.close()
            logging.info("Body disconnected from %s", peer)

    def _handle_message(
        self,
        connection: sqlite3.Connection,
        message: dict[str, Any],
        reward_tracker: ExplorationReward,
        pending_holder: list[dict[str, Any] | None],
        cognitive_holder: list[CognitiveMemory | None],
    ) -> None:
        pending = pending_holder[0]
        record_id = record_message(connection, message)
        message_type = message["message_type"]
        agent_id = message["agent_id"]
        run_id = message["run_id"]
        sequence = message["sequence"]

        if cognitive_holder[0] is None:
            cognitive_holder[0] = CognitiveMemory(connection, agent_id, run_id)
        elif (
            cognitive_holder[0].agent_id != agent_id
            or cognitive_holder[0].run_id != run_id
        ):
            raise ValueError("A brain connection cannot switch agent or run identity.")
        cognitive = cognitive_holder[0]
        cognitive_runtime = self.server.get_cognitive_runtime(connection, agent_id)

        response: dict[str, Any] = {
            "ok": True,
            "sequence": sequence,
            "record_id": record_id,
        }

        if message_type == "event":
            payload = message["payload"]
            event_name = payload.get("event_type", "unknown")
            logging.info("Saved event: %s", event_name)
            if event_name == "neural_action_outcome":
                reward_tracker.observe_event(
                    payload,
                    expected_observation_sequence=(
                        pending.get("observation_sequence")
                        if pending is not None else None
                    ),
                )
            if event_name == "policy_movement_stalled":
                eligible_pending = (
                    pending is not None
                    and pending.get("policy_trainable") is True
                    and pending.get("policy_action_attempted") is True
                )
                reward_tracker.observe_event(
                    payload,
                    expected_observation_sequence=(
                        pending.get("observation_sequence")
                        if eligible_pending else None
                    ),
                    expected_action_name=(
                        pending.get("action_name")
                        if eligible_pending else None
                    ),
                )

            # Execution telemetry is separate from reward. Only matching body
            # evidence may mark a policy action as executed.
            _record_policy_execution_evidence(pending, event_name, payload)

            override_recorded = _record_policy_override_evidence(
                pending, event_name, payload
            )
            if override_recorded:
                if pending is not None:
                    reward_tracker.discard_movement_stall(
                        pending.get("observation_sequence")
                    )
                boundary_marked = self.server.agent.mark_rollout_boundary()
                exclusion_label = {
                    "safety_override": "Safety override",
                    "control_override": "Control override",
                    "action_rejected": "Rejected policy action",
                    "movement_action_rejected": "Rejected movement action",
                }[event_name]
                if pending.get("policy_action_attempted") is True:
                    logging.info(
                        "%s interrupted already-attempted policy action %s; "
                        "excluded it from PPO and censored the predictive outcome "
                        "because no interruption-time state snapshot was captured%s.",
                        exclusion_label,
                        pending["action_name"],
                        " and a GAE boundary was recorded" if boundary_marked else "",
                    )
                else:
                    logging.info(
                        "%s occurred before policy action %s was attempted; "
                        "excluded it from PPO and predictive learning%s.",
                        exclusion_label,
                        pending["action_name"],
                        " and a GAE boundary was recorded" if boundary_marked else "",
                    )

            if event_name in ("death", "run_ended") and pending is not None:
                if _terminal_event_has_observed_outcome(event_name):
                    reward, components = reward_tracker.terminal_reward(
                        event_name,
                        observation_sequence=pending.get("observation_sequence"),
                    )
                    death_observation = _merge_death_context(
                        pending["observation"], payload
                    )
                    if death_observation != pending["observation"]:
                        cognitive.refresh_latest_observation(death_observation)
                    # Keep the original policy observation intact for the
                    # persisted transition and PPO. The terminal snapshot is the
                    # next state supplied to cognitive memory, not a replacement
                    # for the state on which the action was selected.
                    self._finish_transition(
                        connection,
                        pending,
                        agent_id=agent_id,
                        run_id=run_id,
                        next_observation=death_observation,
                        next_observation_sequence=None,
                        reward=reward,
                        reward_components=components,
                        done=True,
                        cognitive=cognitive,
                        cognitive_runtime=cognitive_runtime,
                        policy_action_attempted=_policy_transition_has_observed_outcome(pending),
                        death_observed=True,
                    )
                else:
                    # A clean run shutdown is not an observed result for the
                    # action still in flight. Keep its decision/event records,
                    # but do not manufacture a zero-reward transition for PPO
                    # or the empirical world model.
                    reward_tracker.discard_movement_stall(
                        pending.get("observation_sequence")
                    )
                    logging.info(
                        "Run ended with pending action %s; outcome was unobserved, "
                        "so the censored transition was not used for learning.",
                        pending["action_name"],
                    )
                pending = None
                pending_holder[0] = None

            if event_name == "run_ended":
                metrics = self.server.agent.flush_rollout(minimum_size=2)
                self._save_update(connection, agent_id, run_id, metrics)
                if metrics is None:
                    discarded = self.server.agent.discard_partial_rollout()
                    if discarded:
                        logging.info(
                            "Kept %s transitions in SQLite; discarded undersized "
                            "on-policy rollout from RAM at run end.",
                            discarded,
                        )

            self._reply(response)
            return

        observation = message["payload"]
        if pending is not None:
            reward, components = reward_tracker.step_reward(
                pending["observation"],
                observation,
                observation_sequence=pending.get("observation_sequence"),
            )
            self._finish_transition(
                connection,
                pending,
                agent_id=agent_id,
                run_id=run_id,
                next_observation=observation,
                next_observation_sequence=sequence,
                reward=reward,
                reward_components=components,
                done=False,
                cognitive=cognitive,
                cognitive_runtime=cognitive_runtime,
                policy_action_attempted=_policy_transition_has_observed_outcome(pending),
            )
        else:
            reward_tracker.observe_initial(observation)
            observation["memory_context"] = cognitive.observe(observation, sequence)
            observation["cognitive_signals"] = cognitive_runtime.observe(
                connection, observation
            )

        decision = self.server.agent.choose_action(observation)
        selected_prediction = cognitive_runtime.predict(
            observation, decision["action_name"]
        )
        memory_context = observation.get("memory_context", {})
        if not isinstance(memory_context, dict):
            memory_context = {}
        decision_id = record_decision(
            connection,
            agent_id,
            run_id,
            sequence,
            {
                "action_name": decision["action_name"],
                "action_parameters": decision["action_parameters"],
                "duration_ticks": decision["duration_ticks"],
                "value_estimate": decision["value_estimate"],
                "probabilities": decision["probabilities"],
                "policy_context": {
                    "encoder_schema_version": OBSERVATION_SCHEMA_VERSION,
                    "observation_size": OBSERVATION_SIZE,
                    "training_enabled": bool(self.server.agent.training_enabled),
                    "checkpoint_status": self.server.agent.checkpoint_status,
                    "seed": self.server.agent.seed,
                    "temperature": self.server.agent.temperature,
                    "memory_features": memory_context.get("features", []),
                    "entity_features": memory_context.get("entity_features", []),
                },
            },
        )

        pending = {
            "observation_sequence": sequence,
            "observation": observation,
            "action_index": decision["action_index"],
            "action_name": decision["action_name"],
            "action_parameters": decision["action_parameters"],
            "old_log_probability": decision["log_probability"],
            "value_estimate": decision["value_estimate"],
            "policy_trainable": True,
            "policy_action_attempted": False,
            "predicted_outcome": selected_prediction,
        }
        pending_holder[0] = pending

        response["decision_id"] = decision_id
        response["cognition"] = _build_cognition_payload(
            observation, memory_context, selected_prediction
        )
        response["action"] = {
            "name": decision["action_name"],
            **decision["action_parameters"],
            "duration_ticks": decision["duration_ticks"],
        }
        response["policy"] = {
            "value_estimate": decision["value_estimate"],
            "probabilities": decision["probabilities"],
            "memory": {
                "features": memory_context.get("features", []),
                "salient_entities": memory_context.get("salient_entities", []),
                "recalled_episode_count": memory_context.get("recalled_episode_count", 0),
                "recent_harm_rate": memory_context.get("recent_harm_rate", 0.0),
            },
        }
        self._reply(response)


class BrainServer(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    # Wait for request handlers to close their SQLite connections during shutdown.
    daemon_threads = False
    block_on_close = True

    def __init__(
        self,
        port: int,
        database_path: str | Path,
        agent: BrainAgent,
        *,
        discovery_reward: float = ExplorationReward.DISCOVERY_REWARD,
    ) -> None:
        self.database_path = Path(database_path)
        self.agent = agent
        # Reuse the reward class's finite-range validation before opening sockets.
        self.discovery_reward = ExplorationReward(
            discovery_reward=discovery_reward
        ).discovery_reward
        self.agent_lock = threading.Lock()
        self.cognitive_runtimes: dict[str, CognitiveRuntime] = {}
        self.cognitive_runtimes_lock = threading.Lock()
        super().__init__((HOST, port), BrainRequestHandler)

    def server_close(self) -> None:
        # ThreadingMixIn.server_close waits for non-daemon request handlers;
        # then buffered per-agent motivation snapshots can be flushed safely.
        super().server_close()
        if not self.cognitive_runtimes:
            return
        connection = open_database(self.database_path)
        try:
            with self.cognitive_runtimes_lock:
                runtimes = tuple(self.cognitive_runtimes.values())
            for runtime in runtimes:
                runtime.flush(connection)
        except Exception:
            logging.exception("Failed to flush cognitive snapshots during shutdown")
        finally:
            connection.close()

    def flush_agent_cognitive_state(
        self, connection: sqlite3.Connection, agent_id: str
    ) -> None:
        """Flush one agent's buffered cognition at a body-connection boundary."""
        with self.agent_lock:
            runtime = self.get_cognitive_runtime(connection, agent_id)
            runtime.flush(connection)

    def get_cognitive_runtime(
        self, connection: sqlite3.Connection, agent_id: str
    ) -> CognitiveRuntime:
        """Reuse one persisted cognitive runtime per agent across runs/connections."""
        with self.cognitive_runtimes_lock:
            runtime = self.cognitive_runtimes.get(agent_id)
            if runtime is None:
                runtime = CognitiveRuntime(connection, agent_id)
                self.cognitive_runtimes[agent_id] = runtime
            return runtime


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run MINEBRAIN's local neural policy, PPO trainer, and memory service."
    )
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB_PATH)
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--temperature", type=float, default=1.0)
    parser.add_argument(
        "--discovery-reward",
        type=float,
        default=ExplorationReward.DISCOVERY_REWARD,
        help=(
            "Reward for entering a newly observed 4x4 cell. Set to 0 to ablate "
            "the hand-designed exploration bonus while retaining observed outcome feedback."
        ),
    )
    policy_group = parser.add_mutually_exclusive_group()
    policy_group.add_argument(
        "--baseline",
        action="store_true",
        help="Evaluate the preserved untrained baseline without PPO updates.",
    )
    policy_group.add_argument(
        "--eval-trained",
        action="store_true",
        help="Evaluate the saved PPO-trained policy without further training.",
    )
    args = parser.parse_args()

    legacy_trained_checkpoint = DEFAULT_TRAINED_CHECKPOINT_PATH.with_name(
        DEFAULT_TRAINED_CHECKPOINT_PATH.name.replace("_v6.pt", "_v5.pt")
    )
    if (
        args.eval_trained
        and not DEFAULT_TRAINED_CHECKPOINT_PATH.exists()
        and not legacy_trained_checkpoint.exists()
    ):
        parser.error(
            "No trained checkpoint exists yet: "
            f"{DEFAULT_TRAINED_CHECKPOINT_PATH}. Run PPO training first."
        )

    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535.")

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [BRAIN] %(levelname)s: %(message)s",
        datefmt="%H:%M:%S",
    )

    connection = open_database(args.db)
    connection.close()

    evaluation_path = DEFAULT_TRAINED_CHECKPOINT_PATH
    if args.eval_trained and not evaluation_path.exists() and legacy_trained_checkpoint.exists():
        evaluation_path = legacy_trained_checkpoint
    agent = BrainAgent(
        seed=args.seed,
        temperature=args.temperature,
        train=not (args.baseline or args.eval_trained),
        evaluation_checkpoint_path=(evaluation_path if args.eval_trained else None),
    )
    logging.info("Checkpoint status: %s", agent.checkpoint_status)
    logging.info(
        "Observation inputs: %s | discrete actions: %s",
        OBSERVATION_SIZE,
        len(ACTION_NAMES),
    )
    if args.baseline:
        policy_mode = "frozen untrained baseline evaluation"
    elif args.eval_trained:
        policy_mode = "frozen trained-policy evaluation"
    else:
        policy_mode = "PPO learning enabled"
    logging.info("Policy mode: %s", policy_mode)
    logging.info("Seed: %s", args.seed if args.seed is not None else "random")
    logging.info("Exploration discovery reward: %.4f", args.discovery_reward)
    if agent.training_enabled:
        logging.info("PPO rollout size: %s transitions", agent.trainer.rollout_size)
        logging.info(
            "PPO trained checkpoint: %s",
            agent.trained_checkpoint_path.resolve(),
        )
    elif args.eval_trained:
        logging.info(
            "Using frozen trained checkpoint: %s",
            DEFAULT_TRAINED_CHECKPOINT_PATH.resolve(),
        )
    else:
        logging.info(
            "Using frozen untrained checkpoint: %s",
            agent.checkpoint_path.resolve(),
        )

    with BrainServer(
        args.port,
        args.db,
        agent,
        discovery_reward=args.discovery_reward,
    ) as server:
        logging.info("Listening only on %s:%s", HOST, args.port)
        logging.info("Database: %s", args.db.resolve())
        try:
            server.serve_forever(poll_interval=0.5)
        except KeyboardInterrupt:
            logging.info("Stopping brain server...")
        finally:
            server.server_close()


if __name__ == "__main__":
    main()
