"""Decision adapter base class."""

from abc import ABC, abstractmethod
from typing import Any


class AdapterError(Exception):
    """Raised when a decision adapter cannot get a valid answer."""


class DecisionAdapter(ABC):
    name: str = "adapter"
    version: str = "1.0"

    @abstractmethod
    def decide(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        """Receive a public world snapshot and return a raw decision response dict."""
