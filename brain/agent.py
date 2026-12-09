"""Brain agent with a preserved random baseline and a separate PPO-trained policy."""
from __future__ import annotations

import math
import os
from pathlib import Path
from typing import Any

import torch
from torch.distributions import Categorical

from .encoder import (
    OBSERVATION_SCHEMA_VERSION,
    OBSERVATION_SIZE,
    encode_observation,
)
from .model import ACTION_NAMES, ActorCritic
from .ppo import PPOTrainer

MODEL_VERSION = 2
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CHECKPOINT_PATH = PROJECT_ROOT / "checkpoints" / "minebrain_actor_critic_v2.pt"
DEFAULT_TRAINED_CHECKPOINT_PATH = PROJECT_ROOT / "checkpoints" / "minebrain_ppo_v2.pt"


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

    def _validate_checkpoint(self, checkpoint: Any, label: str) -> dict[str, Any]:
        if not isinstance(checkpoint, dict):
            raise RuntimeError(f"{label} is not a valid checkpoint dictionary.")
        if checkpoint.get("model_version") != MODEL_VERSION:
            raise RuntimeError(
                f"{label} model architecture version is incompatible. "
                "The previous checkpoint is preserved; use a new path."
            )
        if checkpoint.get("observation_size") != OBSERVATION_SIZE:
            raise RuntimeError(f"{label} observation input size is incompatible.")
        if checkpoint.get("observation_schema_version") != OBSERVATION_SCHEMA_VERSION:
            raise RuntimeError(f"{label} observation schema is incompatible.")
        if tuple(checkpoint.get("action_names", ())) != ACTION_NAMES:
            raise RuntimeError(f"{label} action schema is incompatible.")
        if not isinstance(checkpoint.get("model_state_dict"), dict):
            raise RuntimeError(f"{label} is missing model weights.")
        return checkpoint

    def _load_or_create_baseline(self) -> str:
        if self.checkpoint_path.exists():
            checkpoint = torch.load(
                self.checkpoint_path, map_location="cpu", weights_only=True
            )
            checkpoint = self._validate_checkpoint(checkpoint, "Baseline checkpoint")
            self.model.load_state_dict(checkpoint["model_state_dict"], strict=True)
            return "loaded_untrained_baseline"

        self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        torch.save(
            {
                "model_version": MODEL_VERSION,
                "observation_size": OBSERVATION_SIZE,
                "observation_schema_version": OBSERVATION_SCHEMA_VERSION,
                "action_names": ACTION_NAMES,
                "trained": False,
                "model_state_dict": self.model.state_dict(),
            },
            self.checkpoint_path,
        )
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
        if not self.trained_checkpoint_path.exists():
            return "missing"

        checkpoint = torch.load(
            self.trained_checkpoint_path, map_location="cpu", weights_only=True
        )
        checkpoint = self._validate_checkpoint(checkpoint, "PPO checkpoint")
        self.model.load_state_dict(checkpoint["model_state_dict"], strict=True)

        training_state = checkpoint.get("training_state")
        if isinstance(training_state, dict) and self.trainer is not None:
            self.trainer.load_state_dict(training_state)
        return "loaded"

    @torch.inference_mode()
    def choose_action(self, observation: dict[str, Any]) -> dict[str, Any]:
        self.model.eval()
        features = torch.tensor(
            encode_observation(observation), dtype=torch.float32
        ).unsqueeze(0)

        logits, value = self.model(features)
        distribution = Categorical(logits=logits.squeeze(0) / self.temperature)
        action_tensor = distribution.sample()
        action_index = int(action_tensor.item())
        log_probability = float(distribution.log_prob(action_tensor).item())
        probabilities = torch.softmax(
            logits.squeeze(0) / self.temperature, dim=-1
        )

        return {
            "action_name": ACTION_NAMES[action_index],
            "action_index": action_index,
            "duration_ticks": 8,
            "log_probability": log_probability,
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

    def flush_rollout(self, minimum_size: int = 8) -> dict[str, float] | None:
        if not self.training_enabled or self.trainer is None:
            return None
        metrics = self.trainer.flush(minimum_size=minimum_size)
        if metrics is not None:
            self.save_trained_checkpoint()
        return metrics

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
        checkpoint = {
            "model_version": MODEL_VERSION,
            "observation_size": OBSERVATION_SIZE,
            "observation_schema_version": OBSERVATION_SCHEMA_VERSION,
            "action_names": ACTION_NAMES,
            "trained": True,
            "model_state_dict": self.model.state_dict(),
            "training_state": self.trainer.state_dict(),
        }
        torch.save(checkpoint, temporary_path)
        os.replace(temporary_path, self.trained_checkpoint_path)
