"""
src/providers/base.py — Abstract base class for AI providers.

WHY THIS EXISTS:
  Both single-request and batch providers must follow the same interface.
  generate.py never needs to know WHICH provider it's talking to.

WHAT EACH PROVIDER MUST IMPLEMENT:
  - generate(prompt) → raw response text (single request)
  - generate_batch(prompts) → list of raw response texts (batch request)
  - get_provider_name() → "gemini" or other (for logging)
"""

from abc import ABC, abstractmethod


class BaseProvider(ABC):
    """
    Abstract base class. Every AI provider inherits from this.
    """

    @abstractmethod
    def generate(self, prompt):
        """
        Send a prompt to the AI and return the raw response text.

        Raises:
            RateLimitError: if the API returns 429
            Exception: for any other error
        """
        pass

    @abstractmethod
    def generate_batch(self, prompts):
        """
        Send multiple prompts as a batch and return list of response texts.

        Args:
            prompts: list of prompt strings

        Returns:
            list[str | None]: response text for each prompt, or None if that
                              individual request failed

        Raises:
            RateLimitError: if the API returns 429
            Exception: for any other error
        """
        pass

    @abstractmethod
    def get_provider_name(self):
        """Returns the provider name as a string."""
        pass


class RateLimitError(Exception):
    """
    Raised when the API returns a rate limit error (HTTP 429).
    Rate limit → wait 60 seconds, then retry.
    Other error → wait 3 seconds, retry up to 2 times, then skip.
    """
    pass


class MaxRequestsReached(Exception):
    """
    Raised when the max_requests limit has been reached.
    This signals generate.py to stop processing and save progress.
    """
    pass
