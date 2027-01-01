"""PPO trainer for movement and factorized inventory interaction decisions."""
from __future__ import annotations

import math
from typing import Any

import torch
from torch import nn
from torch.distributions import Categorical
from torch.nn import functional as F

from .actions import ACTION_NAMES, ACTION_PARAMETER_HEADS, build_action_masks
from .encoder import encode_observation
from .model import ActorCritic


def _masked_logits(
    logits: torch.Tensor,
    masks: list[list[bool]],
) -> torch.Tensor:
    mask_tensor = torch.tensor(masks, dtype=torch.bool, device=logits.device)
    if mask_tensor.shape != logits.shape:
        raise ValueError("Action mask shape does not match policy logits.")
    if not bool(mask_tensor.any(dim=-1).all().item()):
        raise ValueError("At least one policy row has no available action.")
    return logits.masked_fill(~mask_tensor, -1e9)


class PPOTrainer:
    """On-policy PPO with selected conditional parameter heads."""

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

        action_parameters = transition.get("action_parameters", {})
        if not isinstance(action_parameters, dict):
            raise ValueError("action_parameters must be an object.")
        expected_heads = ACTION_PARAMETER_HEADS.get(ACTION_NAMES[action_index], ())
        if set(action_parameters) != set(expected_heads):
            raise ValueError(
                f"{ACTION_NAMES[action_index]} requires exactly these parameters: "
                f"{list(expected_heads)}."
            )

        masks = build_action_masks(
            transition["observation"],
            action_name=ACTION_NAMES[action_index],
        )
        if not masks["action"][action_index]:
            raise ValueError("Transition contains an unavailable action.")
        for head_name in expected_heads:
            parameter = action_parameters[head_name]
            if isinstance(parameter, bool) or not isinstance(parameter, int):
                raise ValueError(f"{head_name} must be an integer.")
            if not 0 <= parameter < len(masks[head_name]):
                raise ValueError(f"{head_name} is outside its parameter space.")
            if not masks[head_name][parameter]:
                raise ValueError(f"{head_name} selects an unavailable parameter.")

        trajectory_end = transition.get("trajectory_end", False)
        if not isinstance(trajectory_end, bool):
            raise ValueError("trajectory_end must be a boolean.")

        self.rollout.append({
            **transition,
            "action_parameters": dict(action_parameters),
            "trajectory_end": trajectory_end,
        })
        self.total_timesteps += 1
        if len(self.rollout) >= self.rollout_size:
            return self.update()
        return None

    def flush(self, minimum_size: int = 2) -> dict[str, float] | None:
        """Train a shorter final rollout when at least two samples are available."""
        if minimum_size < 2:
            raise ValueError("minimum_size must be at least 2 for PPO.")
        if len(self.rollout) >= minimum_size:
            return self.update()
        return None

    def mark_rollout_boundary(self) -> bool:
        """Stop GAE from crossing a step executed outside the neural policy."""
        if not self.rollout:
            return False
        self.rollout[-1]["trajectory_end"] = True
        return True

    def discard_partial_rollout(self) -> int:
        """Discard a too-small on-policy batch after its transitions are persisted."""
        discarded = len(self.rollout)
        self.rollout.clear()
        return discarded

    def _evaluate_action_batch(
        self,
        batch: list[dict[str, Any]],
        states: torch.Tensor,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        action_logits, predicted_values, parameter_logits = (
            self.model.forward_with_parameters(states)
        )
        observation_masks = [
            build_action_masks(
                item["observation"],
                action_name=ACTION_NAMES[item["action_index"]],
            )
            for item in batch
        ]
        masked_action_logits = _masked_logits(
            action_logits,
            [mask["action"] for mask in observation_masks],
        )
        action_distribution = Categorical(
            logits=masked_action_logits / self.temperature
        )
        actions = torch.tensor(
            [item["action_index"] for item in batch],
            dtype=torch.int64,
            device=states.device,
        )
        base_log_probabilities = action_distribution.log_prob(actions)
        base_entropies = action_distribution.entropy()
        log_probability_rows = list(torch.unbind(base_log_probabilities))
        entropy_rows = list(torch.unbind(base_entropies))

        for batch_index, item in enumerate(batch):
            action_name = ACTION_NAMES[item["action_index"]]
            expected_heads = ACTION_PARAMETER_HEADS.get(action_name, ())
            for head_name in expected_heads:
                logits = parameter_logits[head_name][batch_index]
                mask = observation_masks[batch_index][head_name]
                mask_tensor = torch.tensor(
                    mask, dtype=torch.bool, device=logits.device
                )
                if mask_tensor.numel() != logits.numel() or not bool(mask_tensor.any().item()):
                    raise ValueError(
                        f"{head_name} has no valid parameters for a stored transition."
                    )
                distribution = Categorical(
                    logits=logits.masked_fill(~mask_tensor, -1e9) / self.temperature
                )
                parameter = torch.tensor(
                    item["action_parameters"][head_name],
                    dtype=torch.int64,
                    device=states.device,
                )
                log_probability_rows[batch_index] = (
                    log_probability_rows[batch_index]
                    + distribution.log_prob(parameter)
                )
                entropy_rows[batch_index] = (
                    entropy_rows[batch_index] + distribution.entropy()
                )

        return (
            torch.stack(log_probability_rows),
            predicted_values,
            torch.stack(entropy_rows),
        )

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
        trajectory_ends = torch.tensor(
            [item.get("trajectory_end", False) for item in batch],
            dtype=torch.float32,
        )

        self.model.eval()
        with torch.no_grad():
            _, next_values, _ = self.model.forward_with_parameters(next_states)

        advantages = torch.zeros_like(rewards)
        generalized_advantage = 0.0
        for index in reversed(range(len(batch))):
            continuation = 1.0 - dones[index]
            trace_continuation = 1.0 - torch.maximum(
                dones[index], trajectory_ends[index]
            )
            delta = (
                rewards[index]
                + self.gamma * next_values[index] * continuation
                - old_values[index]
            )
            generalized_advantage = (
                delta
                + self.gamma
                * self.gae_lambda
                * trace_continuation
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
            new_log_probs, predicted_values, entropy_values = (
                self._evaluate_action_batch(batch, states)
            )
            ratios = torch.exp(new_log_probs - old_log_probs)
            unclipped = ratios * normalized_advantages
            clipped = torch.clamp(
                ratios, 1.0 - self.clip_ratio, 1.0 + self.clip_ratio
            ) * normalized_advantages
            policy_loss = -torch.minimum(unclipped, clipped).mean()
            value_loss = F.mse_loss(predicted_values, returns)
            entropy_mean = entropy_values.mean()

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
