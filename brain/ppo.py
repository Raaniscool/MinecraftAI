"""Small CPU-friendly Proximal Policy Optimization trainer."""
from __future__ import annotations

import math
from typing import Any

import torch
from torch import nn
from torch.distributions import Categorical
from torch.nn import functional as F

from .encoder import encode_observation
from .model import ACTION_NAMES, ActorCritic


class PPOTrainer:
    """On-policy PPO trainer with generalized advantage estimation."""

    def __init__(
        self,
        model: ActorCritic,
        *,
        learning_rate: float = 3e-4,
        gamma: float = 0.99,
        gae_lambda: float = 0.95,
        clip_ratio: float = 0.2,
        value_coefficient: float = 0.5,
        entropy_coefficient: float = 0.01,
        update_epochs: int = 4,
        rollout_size: int = 32,
        temperature: float = 1.0,
    ) -> None:
        if not 0.0 < gamma <= 1.0:
            raise ValueError("gamma must be in (0, 1].")
        if not 0.0 < gae_lambda <= 1.0:
            raise ValueError("gae_lambda must be in (0, 1].")
        if not 0.0 < clip_ratio < 1.0:
            raise ValueError("clip_ratio must be in (0, 1).")
        if rollout_size < 2:
            raise ValueError("rollout_size must be at least 2.")
        if not math.isfinite(temperature) or not 0.1 <= temperature <= 5.0:
            raise ValueError("temperature must be between 0.1 and 5.0.")

        self.model = model
        self.gamma = gamma
        self.gae_lambda = gae_lambda
        self.clip_ratio = clip_ratio
        self.value_coefficient = value_coefficient
        self.entropy_coefficient = entropy_coefficient
        self.update_epochs = update_epochs
        self.rollout_size = rollout_size
        self.temperature = temperature
        self.optimizer = torch.optim.Adam(
            self.model.parameters(), lr=learning_rate, eps=1e-5
        )
        self.rollout: list[dict[str, Any]] = []
        self.update_count = 0
        self.total_timesteps = 0
        self.last_metrics: dict[str, float] | None = None

    def add_transition(self, transition: dict[str, Any]) -> dict[str, float] | None:
        required = {
            "observation",
            "action_index",
            "old_log_probability",
            "value_estimate",
            "reward",
            "next_observation",
            "done",
        }
        if not isinstance(transition, dict) or not required.issubset(transition):
            raise ValueError("Transition is missing required fields.")

        action_index = transition["action_index"]
        if isinstance(action_index, bool) or not isinstance(action_index, int):
            raise ValueError("action_index must be an integer.")
        if not 0 <= action_index < len(ACTION_NAMES):
            raise ValueError("action_index is outside the action space.")
        for key in ("old_log_probability", "value_estimate", "reward"):
            value = transition[key]
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(float(value))
            ):
                raise ValueError(f"{key} must be a finite number.")
        if not isinstance(transition["done"], bool):
            raise ValueError("done must be a boolean.")

        self.rollout.append(dict(transition))
        self.total_timesteps += 1
        if len(self.rollout) >= self.rollout_size:
            return self.update()
        return None

    def flush(self, minimum_size: int = 8) -> dict[str, float] | None:
        """Train a shorter final rollout when enough samples are available."""
        if len(self.rollout) >= minimum_size:
            return self.update()
        return None

    def discard_partial_rollout(self) -> int:
        """Discard a too-small on-policy batch after its transitions are persisted."""
        discarded = len(self.rollout)
        self.rollout.clear()
        return discarded

    def update(self) -> dict[str, float]:
        if len(self.rollout) < 2:
            raise RuntimeError("PPO needs at least two transitions to update.")

        batch = self.rollout
        self.rollout = []

        states = torch.tensor(
            [encode_observation(item["observation"]) for item in batch],
            dtype=torch.float32,
        )
        next_states = torch.tensor(
            [encode_observation(item["next_observation"]) for item in batch],
            dtype=torch.float32,
        )
        actions = torch.tensor(
            [item["action_index"] for item in batch], dtype=torch.int64
        )
        old_log_probs = torch.tensor(
            [item["old_log_probability"] for item in batch], dtype=torch.float32
        )
        old_values = torch.tensor(
            [item["value_estimate"] for item in batch], dtype=torch.float32
        )
        rewards = torch.tensor(
            [item["reward"] for item in batch], dtype=torch.float32
        )
        dones = torch.tensor(
            [item["done"] for item in batch], dtype=torch.float32
        )

        self.model.eval()
        with torch.no_grad():
            _, next_values = self.model(next_states)

        advantages = torch.zeros_like(rewards)
        generalized_advantage = 0.0
        for index in reversed(range(len(batch))):
            continuation = 1.0 - dones[index]
            delta = (
                rewards[index]
                + self.gamma * next_values[index] * continuation
                - old_values[index]
            )
            generalized_advantage = (
                delta
                + self.gamma
                * self.gae_lambda
                * continuation
                * generalized_advantage
            )
            advantages[index] = generalized_advantage

        returns = advantages + old_values
        normalized_advantages = (
            advantages - advantages.mean()
        ) / (advantages.std(unbiased=False) + 1e-8)

        policy_losses: list[float] = []
        value_losses: list[float] = []
        entropies: list[float] = []
        approximate_kls: list[float] = []
        clip_fractions: list[float] = []

        self.model.train()
        for _ in range(self.update_epochs):
            logits, predicted_values = self.model(states)
            distribution = Categorical(logits=logits / self.temperature)
            new_log_probs = distribution.log_prob(actions)
            entropy = distribution.entropy()

            ratios = torch.exp(new_log_probs - old_log_probs)
            unclipped = ratios * normalized_advantages
            clipped = torch.clamp(
                ratios, 1.0 - self.clip_ratio, 1.0 + self.clip_ratio
            ) * normalized_advantages
            policy_loss = -torch.minimum(unclipped, clipped).mean()
            value_loss = F.mse_loss(predicted_values, returns)
            entropy_mean = entropy.mean()

            loss = (
                policy_loss
                + self.value_coefficient * value_loss
                - self.entropy_coefficient * entropy_mean
            )

            self.optimizer.zero_grad(set_to_none=True)
            loss.backward()
            nn.utils.clip_grad_norm_(self.model.parameters(), max_norm=0.5)
            self.optimizer.step()

            policy_losses.append(float(policy_loss.detach().item()))
            value_losses.append(float(value_loss.detach().item()))
            entropies.append(float(entropy_mean.detach().item()))
            approximate_kls.append(
                float((old_log_probs - new_log_probs).mean().detach().item())
            )
            clip_fractions.append(
                float(
                    ((ratios - 1.0).abs() > self.clip_ratio)
                    .float()
                    .mean()
                    .detach()
                    .item()
                )
            )

        self.model.eval()
        self.update_count += 1
        metrics = {
            "update_count": float(self.update_count),
            "total_timesteps": float(self.total_timesteps),
            "batch_size": float(len(batch)),
            "policy_loss": sum(policy_losses) / len(policy_losses),
            "value_loss": sum(value_losses) / len(value_losses),
            "entropy": sum(entropies) / len(entropies),
            "approx_kl": sum(approximate_kls) / len(approximate_kls),
            "clip_fraction": sum(clip_fractions) / len(clip_fractions),
            "reward_mean": float(rewards.mean().item()),
            "reward_sum": float(rewards.sum().item()),
        }
        self.last_metrics = metrics
        return metrics

    def state_dict(self) -> dict[str, Any]:
        return {
            "optimizer_state_dict": self.optimizer.state_dict(),
            "update_count": self.update_count,
            "total_timesteps": self.total_timesteps,
        }

    def load_state_dict(self, state: dict[str, Any]) -> None:
        optimizer_state = state.get("optimizer_state_dict")
        if isinstance(optimizer_state, dict):
            self.optimizer.load_state_dict(optimizer_state)
        self.update_count = int(state.get("update_count", 0))
        self.total_timesteps = int(state.get("total_timesteps", 0))
