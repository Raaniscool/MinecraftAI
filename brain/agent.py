"""Untrained stochastic policy wrapper for MINEBRAIN."""
from __future__ import annotations

import math
from typing import Any

import torch
from torch.distributions import Categorical

from .encoder import encode_observation
from .model import ACTION_NAMES, ActorCritic


class BrainAgent:
    def __init__(self, seed: int | None = None, temperature: float = 1.0) -> None:
        if not math.isfinite(temperature) or not 0.1 <= temperature <= 5.0:
            raise ValueError("temperature must be between 0.1 and 5.0.")

        torch.set_num_threads(1)
        if seed is not None:
            torch.manual_seed(seed)

        self.seed = seed
        self.temperature = temperature
        self.model = ActorCritic().cpu().eval()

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
            "probabilities": [
                float(probability)
                for probability in probabilities.tolist()
            ],
        }
