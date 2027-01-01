"""CPU-friendly actor-critic with factorized inventory interaction heads."""
from __future__ import annotations

import torch
from torch import nn

from .actions import ACTION_NAMES, PARAMETER_HEAD_SIZES
from .encoder import OBSERVATION_SIZE


class ActorCritic(nn.Module):
    """Shared encoder with one action head and bounded argument heads.

    The action head chooses *what operation* to perform. Parameter heads
    choose targets, slots, or equipment destinations when that operation
    requires arguments. The body adapter still validates every request.
    """

    def __init__(
        self,
        observation_size: int = OBSERVATION_SIZE,
        action_count: int = len(ACTION_NAMES),
        hidden_size: int = 64,
    ) -> None:
        super().__init__()
        if action_count != len(ACTION_NAMES):
            raise ValueError("action_count must match the shared action schema.")

        self.trunk = nn.Sequential(
            nn.Linear(observation_size, hidden_size),
            nn.Tanh(),
            nn.Linear(hidden_size, hidden_size),
            nn.Tanh(),
        )
        self.policy_head = nn.Linear(hidden_size, action_count)
        self.parameter_heads = nn.ModuleDict({
            name: nn.Linear(hidden_size, size)
            for name, size in PARAMETER_HEAD_SIZES.items()
        })
        self.value_head = nn.Linear(hidden_size, 1)
        self._initialize_weights()

    def _initialize_weights(self) -> None:
        for module in self.trunk:
            if isinstance(module, nn.Linear):
                nn.init.orthogonal_(module.weight, gain=1.0)
                nn.init.zeros_(module.bias)

        nn.init.orthogonal_(self.policy_head.weight, gain=0.01)
        nn.init.zeros_(self.policy_head.bias)
        for head in self.parameter_heads.values():
            nn.init.orthogonal_(head.weight, gain=0.01)
            nn.init.zeros_(head.bias)
        nn.init.orthogonal_(self.value_head.weight, gain=1.0)
        nn.init.zeros_(self.value_head.bias)

    def forward_with_parameters(
        self, observations: torch.Tensor
    ) -> tuple[torch.Tensor, torch.Tensor, dict[str, torch.Tensor]]:
        features = self.trunk(observations)
        action_logits = self.policy_head(features)
        parameter_logits = {
            name: head(features)
            for name, head in self.parameter_heads.items()
        }
        values = self.value_head(features).squeeze(-1)
        return action_logits, values, parameter_logits

    def forward(self, observations: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        """Keep the original two-output call shape for simple diagnostics."""
        action_logits, values, _ = self.forward_with_parameters(observations)
        return action_logits, values
