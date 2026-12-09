"""Small CPU-friendly actor-critic network for the first prototype."""
from __future__ import annotations

import torch
from torch import nn

from .encoder import OBSERVATION_SIZE

ACTION_NAMES = (
    "idle",
    "forward",
    "backward",
    "strafe_left",
    "strafe_right",
    "jump",
    "forward_jump",
    "look_left",
    "look_right",
)


class ActorCritic(nn.Module):
    """Shared MLP trunk with separate policy and value heads.

    This network starts untrained. Its initial outputs are useful for testing
    the perception-to-action pipeline, not evidence of learned competence.
    """

    def __init__(
        self,
        observation_size: int = OBSERVATION_SIZE,
        action_count: int = len(ACTION_NAMES),
        hidden_size: int = 64,
    ) -> None:
        super().__init__()
        self.trunk = nn.Sequential(
            nn.Linear(observation_size, hidden_size),
            nn.Tanh(),
            nn.Linear(hidden_size, hidden_size),
            nn.Tanh(),
        )
        self.policy_head = nn.Linear(hidden_size, action_count)
        self.value_head = nn.Linear(hidden_size, 1)
        self._initialize_weights()

    def _initialize_weights(self) -> None:
        for module in self.trunk:
            if isinstance(module, nn.Linear):
                nn.init.orthogonal_(module.weight, gain=1.0)
                nn.init.zeros_(module.bias)

        # Small initial policy logits keep early action probabilities close
        # to uniform, so random initialization does not create a false skill.
        nn.init.orthogonal_(self.policy_head.weight, gain=0.01)
        nn.init.zeros_(self.policy_head.bias)
        nn.init.orthogonal_(self.value_head.weight, gain=1.0)
        nn.init.zeros_(self.value_head.bias)

    def forward(self, observations: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        features = self.trunk(observations)
        logits = self.policy_head(features)
        values = self.value_head(features).squeeze(-1)
        return logits, values
