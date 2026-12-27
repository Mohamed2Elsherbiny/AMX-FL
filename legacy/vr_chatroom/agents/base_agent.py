"""
RAIOSAgent base for the VR chatroom PoC runtime.
"""
from abc import ABC, abstractmethod
from typing import Any, Dict, List


class RAIOSAgent(ABC):
    agent_id = "base"

    def __init__(self, kernel):
        self.kernel = kernel

    @abstractmethod
    def run(self, **kwargs) -> Dict[str, Any]:
        ...
