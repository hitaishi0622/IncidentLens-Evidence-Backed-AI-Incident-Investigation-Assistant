from abc import ABC, abstractmethod


class BedrockProvider(ABC):
    @abstractmethod
    def is_available(self) -> bool:
        """Return whether synthesis can be used without credentials."""

    @abstractmethod
    def generate(self, prompt: str) -> str:
        """Generate a provider response."""


class MockBedrockProvider(BedrockProvider):
    def is_available(self) -> bool:
        return True

    def generate(self, prompt: str) -> str:
        del prompt
        return '{"status":"insufficient_evidence","reason":"mock_provider"}'
