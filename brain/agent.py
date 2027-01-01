"""Neural policy with preserved checkpoint lineage and interaction parameters."""
from __future__ import annotations

import logging
import math
import os
from pathlib import Path
from typing import Any

import torch
from torch.distributions import Categorical

from .actions import ACTION_NAMES, ACTION_PARAMETER_HEADS, build_action_masks
from .encoder import (
    CANDIDATE_FEATURE_COUNT,
    LEGACY_CANDIDATE_FEATURE_COUNT,
    MEMORY_FEATURE_COUNT,
    NAVIGATION_FEATURE_COUNT,
    LEGACY_V12_OBSERVATION_SIZE,
    PLACEMENT_CANDIDATE_FEATURE_COUNT,
    OBSERVATION_SCHEMA_VERSION,
    OBSERVATION_SIZE,
    encode_observation,
)
from .model import ActorCritic
from .ppo import PPOTrainer

MODEL_VERSION = 13
LEGACY_V12_MODEL_VERSION = 12
LEGACY_V11_MODEL_VERSION = 11
LEGACY_V11_ACTION_NAMES = tuple(
    name for name in ACTION_NAMES if name not in {
        "sneak", "backward_jump", "sneak_backward", "sneak_left",
        "sneak_right", "sprint_left", "sprint_right", "sprint_jump",
        "look_up", "look_down", "swim_up", "swim_down",
    }
)
LEGACY_V10_MODEL_VERSION = 10
LEGACY_V10_ACTION_NAMES = tuple(
    name for name in LEGACY_V11_ACTION_NAMES
    if name not in {"sneak_forward", "sprint_forward"}
)
LEGACY_V9_MODEL_VERSION = 9
LEGACY_V9_ACTION_NAMES = tuple(
    name for name in LEGACY_V10_ACTION_NAMES if name != "place_block"
)
LEGACY_V8_MODEL_VERSION = 8
LEGACY_V8_ACTION_NAMES = tuple(
    "attack_hostile" if name == "attack_entity" else name
    for name in LEGACY_V9_ACTION_NAMES
)
LEGACY_V5_MODEL_VERSION = 5
LEGACY_V6_MODEL_VERSION = 6
LEGACY_V7_MODEL_VERSION = 7
LEGACY_V5_OBSERVATION_SCHEMA_VERSION = 5
LEGACY_V6_OBSERVATION_SCHEMA_VERSION = 6
LEGACY_V7_OBSERVATION_SCHEMA_VERSION = 7
LEGACY_V8_OBSERVATION_SCHEMA_VERSION = 8
LEGACY_V9_OBSERVATION_SCHEMA_VERSION = 8
LEGACY_V8_OBSERVATION_SIZE = LEGACY_V12_OBSERVATION_SIZE - PLACEMENT_CANDIDATE_FEATURE_COUNT
LEGACY_V9_OBSERVATION_SIZE = LEGACY_V12_OBSERVATION_SIZE - PLACEMENT_CANDIDATE_FEATURE_COUNT
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CHECKPOINT_PATH = PROJECT_ROOT / "checkpoints" / "minebrain_actor_critic_v13.pt"
DEFAULT_TRAINED_CHECKPOINT_PATH = PROJECT_ROOT / "checkpoints" / "minebrain_ppo_v13.pt"


def _masked_distribution(
    logits: torch.Tensor,
    mask: list[bool],
    temperature: float,
) -> Categorical:
    mask_tensor = torch.tensor(mask, dtype=torch.bool, device=logits.device)
    if mask_tensor.numel() != logits.numel() or not bool(mask_tensor.any().item()):
        raise ValueError("A policy distribution has no available choices.")
    masked_logits = logits.masked_fill(~mask_tensor, -1e9)
    return Categorical(logits=masked_logits / temperature)


class BrainAgent:
    def __init__(
        self,
        seed: int | None = None,
        temperature: float = 1.0,
        checkpoint_path: str | Path = DEFAULT_CHECKPOINT_PATH,
        trained_checkpoint_path: str | Path = DEFAULT_TRAINED_CHECKPOINT_PATH,
        train: bool = True,
        evaluation_checkpoint_path: str | Path | None = None,
    ) -> None:
        if not math.isfinite(temperature) or not 0.1 <= temperature <= 5.0:
            raise ValueError("temperature must be between 0.1 and 5.0.")

        torch.set_num_threads(1)
        if seed is not None:
            torch.manual_seed(seed)

        self.seed = seed
        self.temperature = temperature
        self.checkpoint_path = Path(checkpoint_path)
        self.trained_checkpoint_path = Path(trained_checkpoint_path)
        self.training_enabled = train
        self.evaluation_checkpoint_path = (
            Path(evaluation_checkpoint_path)
            if evaluation_checkpoint_path is not None
            else None
        )
        if self.training_enabled and self.evaluation_checkpoint_path is not None:
            raise ValueError("A frozen evaluation checkpoint cannot be used while training.")

        self.model = ActorCritic().cpu()
        baseline_status = self._load_or_create_baseline()
        self.trainer = (
            PPOTrainer(self.model, temperature=self.temperature)
            if self.training_enabled
            else None
        )

        trained_status = "training_disabled"
        if self.training_enabled:
            trained_status = self._load_trained_checkpoint()
        elif self.evaluation_checkpoint_path is not None:
            trained_status = self._load_frozen_evaluation_checkpoint()

        self.checkpoint_status = (
            "loaded_trained"
            if trained_status == "loaded"
            else "loaded_trained_frozen"
            if trained_status == "loaded_frozen"
            else baseline_status
        )
        self.model.eval()

    @staticmethod
    def _reset_legacy_entity_action_heads(state: dict[str, Any], label: str) -> None:
        """Clear weights whose old meaning depended on hand-labelled entity classes."""
        action_weight = state.get("policy_head.weight")
        action_bias = state.get("policy_head.bias")
        changed_indices = (
            ACTION_NAMES.index("interact_entity"),
            ACTION_NAMES.index("attack_entity"),
        )
        if not isinstance(action_weight, torch.Tensor) or action_weight.ndim != 2:
            raise RuntimeError(f"{label} is missing a compatible policy action head.")
        if action_weight.shape[0] != len(ACTION_NAMES):
            raise RuntimeError(f"{label} has an incompatible policy action head.")
        action_weight = action_weight.clone()
        for index in changed_indices:
            action_weight[index].zero_()
        state["policy_head.weight"] = action_weight

        if not isinstance(action_bias, torch.Tensor) or action_bias.ndim != 1:
            raise RuntimeError(f"{label} is missing a compatible policy action bias.")
        if action_bias.shape[0] != len(ACTION_NAMES):
            raise RuntimeError(f"{label} has an incompatible policy action bias.")
        action_bias = action_bias.clone()
        for index in changed_indices:
            action_bias[index].zero_()
        state["policy_head.bias"] = action_bias

        for suffix in ("weight", "bias"):
            key = f"parameter_heads.entity_index.{suffix}"
            value = state.get(key)
            if not isinstance(value, torch.Tensor):
                raise RuntimeError(f"{label} is missing the entity target head.")
            state[key] = torch.zeros_like(value)

    @staticmethod
    def _expand_legacy_action_head(state: dict[str, Any], label: str) -> None:
        """Append a zero-initialized logit for the new place_block action."""
        weight = state.get("policy_head.weight")
        bias = state.get("policy_head.bias")
        legacy_count = len(LEGACY_V9_ACTION_NAMES)
        if (
            not isinstance(weight, torch.Tensor)
            or weight.ndim != 2
            or weight.shape[0] != legacy_count
        ):
            raise RuntimeError(f"{label} has incompatible legacy policy action weights.")
        if (
            not isinstance(bias, torch.Tensor)
            or bias.ndim != 1
            or bias.shape[0] != legacy_count
        ):
            raise RuntimeError(f"{label} has incompatible legacy policy action biases.")
        widened_weight = torch.zeros(
            (len(ACTION_NAMES), weight.shape[1]),
            dtype=weight.dtype,
            device=weight.device,
        )
        widened_weight[:legacy_count] = weight
        widened_bias = torch.zeros(
            (len(ACTION_NAMES),),
            dtype=bias.dtype,
            device=bias.device,
        )
        widened_bias[:legacy_count] = bias
        state["policy_head.weight"] = widened_weight
        state["policy_head.bias"] = widened_bias

    @staticmethod
    def _expand_v11_action_head(state: dict[str, Any], label: str) -> None:
        """Append zero-initialized movement-control logits while preserving v11 outputs."""
        weight = state.get("policy_head.weight")
        bias = state.get("policy_head.bias")
        legacy_count = len(LEGACY_V11_ACTION_NAMES)
        if not isinstance(weight, torch.Tensor) or weight.ndim != 2 or weight.shape[0] != legacy_count:
            raise RuntimeError(f"{label} has incompatible v11 policy action weights.")
        if not isinstance(bias, torch.Tensor) or bias.ndim != 1 or bias.shape[0] != legacy_count:
            raise RuntimeError(f"{label} has incompatible v11 policy action biases.")
        widened_weight = torch.zeros((len(ACTION_NAMES), weight.shape[1]), dtype=weight.dtype, device=weight.device)
        widened_weight[:legacy_count] = weight
        widened_bias = torch.zeros((len(ACTION_NAMES),), dtype=bias.dtype, device=bias.device)
        widened_bias[:legacy_count] = bias
        state["policy_head.weight"] = widened_weight
        state["policy_head.bias"] = widened_bias

    @staticmethod
    def _expand_v10_action_head(state: dict[str, Any], label: str) -> None:
        """Append zero-initialized sneak/sprint logits while preserving v10 outputs."""
        weight = state.get("policy_head.weight")
        bias = state.get("policy_head.bias")
        legacy_count = len(LEGACY_V10_ACTION_NAMES)
        if not isinstance(weight, torch.Tensor) or weight.ndim != 2 or weight.shape[0] != legacy_count:
            raise RuntimeError(f"{label} has incompatible v10 policy action weights.")
        if not isinstance(bias, torch.Tensor) or bias.ndim != 1 or bias.shape[0] != legacy_count:
            raise RuntimeError(f"{label} has incompatible v10 policy action biases.")
        widened_weight = torch.zeros(
            (len(ACTION_NAMES), weight.shape[1]), dtype=weight.dtype, device=weight.device
        )
        widened_weight[:legacy_count] = weight
        widened_bias = torch.zeros(
            (len(ACTION_NAMES),), dtype=bias.dtype, device=bias.device
        )
        widened_bias[:legacy_count] = bias
        state["policy_head.weight"] = widened_weight
        state["policy_head.bias"] = widened_bias

    def _validate_checkpoint(self, checkpoint: Any, label: str) -> dict[str, Any]:
        if not isinstance(checkpoint, dict):
            raise RuntimeError(f"{label} is not a valid checkpoint dictionary.")
        action_names = tuple(checkpoint.get("action_names", ()))
        accepted_action_schemas = (
            ACTION_NAMES,
            LEGACY_V11_ACTION_NAMES,
            LEGACY_V10_ACTION_NAMES,
            LEGACY_V9_ACTION_NAMES,
            LEGACY_V8_ACTION_NAMES,
        )
        if action_names not in accepted_action_schemas:
            raise RuntimeError(f"{label} action schema is incompatible.")
        if not isinstance(checkpoint.get("model_state_dict"), dict):
            raise RuntimeError(f"{label} is missing model weights.")

        old_base_size = (
            LEGACY_V12_OBSERVATION_SIZE
            - MEMORY_FEATURE_COUNT
            - CANDIDATE_FEATURE_COUNT
            - NAVIGATION_FEATURE_COUNT
        )
        old_candidate_end = old_base_size + LEGACY_CANDIDATE_FEATURE_COUNT
        legacy_memory_start = LEGACY_V12_OBSERVATION_SIZE - MEMORY_FEATURE_COUNT
        legacy_version = checkpoint.get("model_version")
        legacy_observation_size = checkpoint.get("observation_size")
        legacy_schema = checkpoint.get("observation_schema_version")

        is_v5 = (
            legacy_version == LEGACY_V5_MODEL_VERSION
            and legacy_observation_size == old_base_size
            and legacy_schema == LEGACY_V5_OBSERVATION_SCHEMA_VERSION
        )
        is_v6 = (
            legacy_version == LEGACY_V6_MODEL_VERSION
            and legacy_observation_size == old_base_size + MEMORY_FEATURE_COUNT
            and legacy_schema == LEGACY_V6_OBSERVATION_SCHEMA_VERSION
        )
        is_v7 = (
            legacy_version == LEGACY_V7_MODEL_VERSION
            and legacy_observation_size == old_candidate_end + MEMORY_FEATURE_COUNT
            and legacy_schema == LEGACY_V7_OBSERVATION_SCHEMA_VERSION
        )
        is_v8 = (
            legacy_version == LEGACY_V8_MODEL_VERSION
            and legacy_observation_size == LEGACY_V8_OBSERVATION_SIZE
            and legacy_schema == LEGACY_V8_OBSERVATION_SCHEMA_VERSION
            and action_names == LEGACY_V8_ACTION_NAMES
        )
        is_v9 = (
            legacy_version == LEGACY_V9_MODEL_VERSION
            and legacy_observation_size == LEGACY_V9_OBSERVATION_SIZE
            and legacy_schema == LEGACY_V9_OBSERVATION_SCHEMA_VERSION
            and action_names == LEGACY_V9_ACTION_NAMES
        )
        is_v12 = (
            legacy_version == LEGACY_V12_MODEL_VERSION
            and legacy_observation_size == LEGACY_V12_OBSERVATION_SIZE
            and legacy_schema == 9
            and action_names == ACTION_NAMES
        )
        is_v11 = (
            legacy_version == LEGACY_V11_MODEL_VERSION
            and legacy_observation_size == LEGACY_V12_OBSERVATION_SIZE
            and legacy_schema == 9
            and action_names == LEGACY_V11_ACTION_NAMES
        )
        is_v10 = (
            legacy_version == LEGACY_V10_MODEL_VERSION
            and legacy_observation_size == LEGACY_V12_OBSERVATION_SIZE
            and legacy_schema == 9
            and action_names == LEGACY_V10_ACTION_NAMES
        )

        if is_v5 or is_v6 or is_v7 or is_v8 or is_v9 or is_v10 or is_v11 or is_v12:
            state = dict(checkpoint["model_state_dict"])
            first_layer = state.get("trunk.0.weight")
            if (
                not isinstance(first_layer, torch.Tensor)
                or first_layer.ndim != 2
                or first_layer.shape[1] != legacy_observation_size
            ):
                raise RuntimeError(f"{label} has incompatible legacy input weights.")

            if is_v10 or is_v11 or is_v12:
                widened = torch.zeros(
                    (first_layer.shape[0], OBSERVATION_SIZE),
                    dtype=first_layer.dtype,
                    device=first_layer.device,
                )
                widened[:, :legacy_observation_size] = first_layer
                state["trunk.0.weight"] = widened
            else:
                widened = torch.zeros(
                    (first_layer.shape[0], OBSERVATION_SIZE),
                    dtype=first_layer.dtype,
                    device=first_layer.device,
                )
                if is_v5:
                    widened[:, :old_base_size] = first_layer[:, :old_base_size]
                elif is_v6:
                    widened[:, :old_base_size] = first_layer[:, :old_base_size]
                    widened[:, legacy_memory_start:LEGACY_V12_OBSERVATION_SIZE] = first_layer[:, old_base_size:]
                elif is_v7:
                    widened[:, :old_candidate_end] = first_layer[:, :old_candidate_end]
                    widened[:, legacy_memory_start:LEGACY_V12_OBSERVATION_SIZE] = first_layer[:, old_candidate_end:]
                else:
                    # v8/v9 already contain the current base, resource/recipe/question
                    # candidate features, navigation inputs, and memory tail. Insert the
                    # new placement-candidate inputs as zero columns before navigation.
                    old_navigation_start = old_candidate_end
                    new_navigation_start = old_base_size + CANDIDATE_FEATURE_COUNT
                    old_navigation_end = old_navigation_start + NAVIGATION_FEATURE_COUNT
                    new_navigation_end = new_navigation_start + NAVIGATION_FEATURE_COUNT
                    widened[:, :old_candidate_end] = first_layer[:, :old_candidate_end]
                    widened[:, new_navigation_start:new_navigation_end] = (
                        first_layer[:, old_navigation_start:old_navigation_end]
                    )
                    widened[:, legacy_memory_start:LEGACY_V12_OBSERVATION_SIZE] = first_layer[:, -MEMORY_FEATURE_COUNT:]
                state["trunk.0.weight"] = widened

            if is_v11:
                self._expand_v11_action_head(state, label)
            elif is_v10:
                self._expand_v10_action_head(state, label)
            elif not is_v12:
                self._expand_legacy_action_head(state, label)

            legacy_entity_semantics = action_names == LEGACY_V8_ACTION_NAMES
            if legacy_entity_semantics:
                self._reset_legacy_entity_action_heads(state, label)

            migrated = dict(checkpoint)
            migrated["model_version"] = MODEL_VERSION
            migrated["observation_size"] = OBSERVATION_SIZE
            migrated["observation_schema_version"] = OBSERVATION_SCHEMA_VERSION
            migrated["action_names"] = ACTION_NAMES
            migrated["model_state_dict"] = state
            migrated["_migrated_model_version"] = True
            migrated["_migrated_action_space"] = True
            if is_v5 or is_v6 or is_v7 or is_v12:
                migrated["_migrated_observation_schema"] = True
            if legacy_entity_semantics:
                migrated["_migrated_policy_semantics"] = True
            migrated.pop("training_state", None)
            return migrated

        if checkpoint.get("model_version") != MODEL_VERSION:
            raise RuntimeError(
                f"{label} model architecture version is incompatible. "
                "The previous checkpoint is preserved; use a new path."
            )
        if action_names != ACTION_NAMES:
            raise RuntimeError(f"{label} action schema is incompatible.")
        if checkpoint.get("observation_size") != OBSERVATION_SIZE:
            raise RuntimeError(f"{label} observation input size is incompatible.")
        if checkpoint.get("observation_schema_version") != OBSERVATION_SCHEMA_VERSION:
            raise RuntimeError(f"{label} observation schema is incompatible.")
        return checkpoint

    def _checkpoint_payload(self, trained: bool) -> dict[str, Any]:
        return {
            "model_version": MODEL_VERSION,
            "observation_size": OBSERVATION_SIZE,
            "observation_schema_version": OBSERVATION_SCHEMA_VERSION,
            "action_names": ACTION_NAMES,
            "trained": trained,
            "model_state_dict": self.model.state_dict(),
        }

    def _load_or_create_baseline(self) -> str:
        legacy_paths = [
            self.checkpoint_path.with_name(
                self.checkpoint_path.name.replace("_v13.pt", f"_v{version}.pt")
            )
            for version in (12, 11, 10, 9, 8, 7, 6, 5)
        ]
        source_path = next((
            candidate for candidate in [self.checkpoint_path, *legacy_paths]
            if candidate.exists()
        ), None)
        if source_path is not None:
            checkpoint = torch.load(
                source_path, map_location="cpu", weights_only=True
            )
            checkpoint = self._validate_checkpoint(checkpoint, "Baseline checkpoint")
            migrated = bool(
                checkpoint.get("_migrated_model_version")
                or checkpoint.get("_migrated_observation_schema")
                or checkpoint.get("_migrated_policy_semantics")
                or checkpoint.get("_migrated_action_space")
            )
            self.model.load_state_dict(checkpoint["model_state_dict"], strict=True)
            if migrated:
                self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
                torch.save(self._checkpoint_payload(trained=False), self.checkpoint_path)
                logging.info(
                    "Imported legacy baseline weights into v13; new perception inputs start at zero and legacy entity-action weights were reset when needed."
                )
                return "migrated_legacy_baseline"
            return "loaded_untrained_baseline"

        self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        torch.save(self._checkpoint_payload(trained=False), self.checkpoint_path)
        return "created_untrained"

    def _load_frozen_evaluation_checkpoint(self) -> str:
        if self.evaluation_checkpoint_path is None:
            raise RuntimeError("No evaluation checkpoint path was provided.")
        if not self.evaluation_checkpoint_path.exists():
            raise FileNotFoundError(
                "Trained evaluation checkpoint does not exist: "
                f"{self.evaluation_checkpoint_path}"
            )

        checkpoint = torch.load(
            self.evaluation_checkpoint_path, map_location="cpu", weights_only=True
        )
        checkpoint = self._validate_checkpoint(
            checkpoint, "Frozen evaluation checkpoint"
        )
        if checkpoint.get("trained") is not True:
            raise RuntimeError(
                "Frozen evaluation checkpoint is not marked as trained."
            )
        self.model.load_state_dict(checkpoint["model_state_dict"], strict=True)
        return "loaded_frozen"

    def _load_trained_checkpoint(self) -> str:
        legacy_paths = [
            self.trained_checkpoint_path.with_name(
                self.trained_checkpoint_path.name.replace("_v13.pt", f"_v{version}.pt")
            )
            for version in (12, 11, 10, 9, 8, 7, 6, 5)
        ]
        source_path = next((
            candidate for candidate in [self.trained_checkpoint_path, *legacy_paths]
            if candidate.exists()
        ), None)
        if source_path is None:
            return "missing"

        checkpoint = torch.load(
            source_path, map_location="cpu", weights_only=True
        )
        checkpoint = self._validate_checkpoint(checkpoint, "PPO checkpoint")
        reset_training_state = bool(
            checkpoint.get("_migrated_candidate_schema")
            or checkpoint.get("_migrated_observation_schema")
            or checkpoint.get("_migrated_policy_semantics")
            or checkpoint.get("_migrated_action_space")
        )
        migrated_model_version = bool(checkpoint.get("_migrated_model_version"))
        self.model.load_state_dict(checkpoint["model_state_dict"], strict=True)

        training_state = checkpoint.get("training_state")
        if isinstance(training_state, dict) and self.trainer is not None and not reset_training_state:
            self.trainer.load_state_dict(training_state)
        if reset_training_state:
            logging.warning(
                "Loaded migrated policy weights; PPO optimizer state was reset for changed observation or action semantics."
            )
            self.save_trained_checkpoint()
        elif migrated_model_version:
            self.save_trained_checkpoint()
        return "loaded"

    @torch.inference_mode()
    def choose_action(self, observation: dict[str, Any]) -> dict[str, Any]:
        self.model.eval()
        features = torch.tensor(
            encode_observation(observation), dtype=torch.float32
        ).unsqueeze(0)
        action_logits, value, parameter_logits = self.model.forward_with_parameters(
            features
        )

        masks = build_action_masks(observation)
        action_distribution = _masked_distribution(
            action_logits.squeeze(0), masks["action"], self.temperature
        )
        action_tensor = action_distribution.sample()
        action_index = int(action_tensor.item())
        log_probability = action_distribution.log_prob(action_tensor)
        probabilities = action_distribution.probs
        action_name = ACTION_NAMES[action_index]
        action_parameters: dict[str, int] = {}

        parameter_masks = build_action_masks(observation, action_name=action_name)
        for head_name in ACTION_PARAMETER_HEADS.get(action_name, ()):
            parameter_distribution = _masked_distribution(
                parameter_logits[head_name].squeeze(0),
                parameter_masks[head_name],
                self.temperature,
            )
            parameter_tensor = parameter_distribution.sample()
            action_parameters[head_name] = int(parameter_tensor.item())
            log_probability = log_probability + parameter_distribution.log_prob(
                parameter_tensor
            )

        return {
            "action_name": action_name,
            "action_index": action_index,
            "action_parameters": action_parameters,
            "duration_ticks": 8 if action_name in {
                "idle", "forward", "backward", "strafe_left",
                "strafe_right", "jump", "forward_jump",
                "sneak_forward", "sprint_forward", "sneak", "backward_jump",
                "sneak_backward", "sneak_left", "sneak_right", "sprint_left",
                "sprint_right", "sprint_jump", "swim_up", "swim_down",
            } else 1,
            "log_probability": float(log_probability.item()),
            "value_estimate": float(value.item()),
            "probabilities": [float(item) for item in probabilities.tolist()],
        }

    def add_transition(self, transition: dict[str, Any]) -> dict[str, float] | None:
        if not self.training_enabled or self.trainer is None:
            return None
        metrics = self.trainer.add_transition(transition)
        if metrics is not None:
            self.save_trained_checkpoint()
        return metrics

    def flush_rollout(self, minimum_size: int = 2) -> dict[str, float] | None:
        if not self.training_enabled or self.trainer is None:
            return None
        metrics = self.trainer.flush(minimum_size=minimum_size)
        if metrics is not None:
            self.save_trained_checkpoint()
        return metrics

    def mark_rollout_boundary(self) -> bool:
        if not self.training_enabled or self.trainer is None:
            return False
        return self.trainer.mark_rollout_boundary()

    def discard_partial_rollout(self) -> int:
        if not self.training_enabled or self.trainer is None:
            return 0
        return self.trainer.discard_partial_rollout()

    def save_trained_checkpoint(self) -> None:
        if not self.training_enabled or self.trainer is None:
            return

        self.trained_checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        temporary_path = self.trained_checkpoint_path.with_name(
            self.trained_checkpoint_path.name + ".tmp"
        )
        checkpoint = self._checkpoint_payload(trained=True)
        checkpoint["training_state"] = self.trainer.state_dict()
        torch.save(checkpoint, temporary_path)
        os.replace(temporary_path, self.trained_checkpoint_path)
