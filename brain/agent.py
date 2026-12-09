"""Untrained stochastic policy wrapper for MINEBRAIN."""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import torch
from torch.distributions import Categorical

from .encoder import OBSERVATION_SIZE, encode_observation
from .model import ACTION_NAMES, ActorCritic

MODEL_VERSION = 1
PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CHECKPOINT_PATH = PROJECT_ROOT / "checkpoints" / "minebrain_actor_critic.pt"


class BrainAgent:
    def __init__(
        self,
        seed: int | None = None,
        temperature: float = 1.0,
        checkpoint_path: str | Path = DEFAULT_CHECKPOINT_PATH,
    ) -> None:
        if not math.isfinite(temperature) or not 0.1 <= temperature <= 5.0:
            raise ValueError("temperature must be between 0.1 and 5.0.")

        torch.set_num_threads(1)
        if seed is not None:
            torch.manual_seed(seed)

        self.seed = seed
        self.temperature = temperature
        self.checkpoint_path = Path(checkpoint_path)
        self.model = ActorCritic().cpu().eval()
        self.checkpoint_status = self._load_or_create_checkpoint()

    def _load_or_create_checkpoint(self) -> str:
        if self.checkpoint_path.exists():
            # weights_only=True avoids unpickling arbitrary Python objects.
            checkpoint = torch.load(
                self.checkpoint_path,
                map_location="cpu",
                weights_only=True,
            )
            if not isinstance(checkpoint, dict):
                raise RuntimeError("Neural checkpoint is not a valid dictionary.")
            if checkpoint.get("model_version") != MODEL_VERSION:
                raise RuntimeError(
                    "Neural checkpoint architecture version is incompatible. "
                    "Keep the file for inspection and choose a new checkpoint path."
                )
            if checkpoint.get("observation_size") != OBSERVATION_SIZE:
                raise RuntimeError("Neural checkpoint observation schema is incompatible.")
            if tuple(checkpoint.get("action_names", ())) != ACTION_NAMES:
                raise RuntimeError("Neural checkpoint action schema is incompatible.")

            state_dict = checkpoint.get("model_state_dict")
            if not isinstance(state_dict, dict):
                raise RuntimeError("Neural checkpoint is missing model weights.")
            self.model.load_state_dict(state_dict, strict=True)
            return "loaded"

        self.checkpoint_path.parent.mkdir(parents=True, exist_ok=True)
        torch.save(
            {
                "model_version": MODEL_VERSION,
                "observation_size": OBSERVATION_SIZE,
                "action_names": ACTION_NAMES,
                "trained": False,
                "model_state_dict": self.model.state_dict(),
            },
            self.checkpoint_path,
        )
        return "created_untrained"

    @torch.inference_mode()
    def choose_action(self, observation: dict[str, Any]) -> dict[str, Any]:
        features = torch.tensor(
            encode_observation(observation), dtype=torch.float32
        ).unsqueeze(0)

        logits, value = self.model(features)
        probabilities = torch.softmax(logits.squeeze(0) / self.temperature, dim=-1)
        distribution = Categorical(probs=probabilities)
        action_index = int(distribution.sample().item())

        return {
            "action_name": ACTION_NAMES[action_index],
            "duration_ticks": 8,
            "value_estimate": float(value.item()),
            "probabilities": [float(item) for item in probabilities.tolist()],
        }
