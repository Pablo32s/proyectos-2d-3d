"""Pro domain exception hierarchy.

Pro keeps its own error hierarchy instead of leaking Free's ``studio.domain.errors``
across the Pro application boundary; infrastructure adapters translate Free errors.
"""

from __future__ import annotations


class ProDomainError(Exception):
    """Base exception for all Pro-layer domain errors."""


class ProValidationError(ProDomainError):
    """Raised when an input violates a Pro value object or pipeline precondition."""


class ProEngineUnavailableError(ProDomainError):
    """Raised when a required engine/adapter (Hunyuan, C++ retopo, Paint) is unavailable."""


class ProBlenderError(ProDomainError):
    """Raised when a headless Blender step fails, times out, or misses outputs."""


class ProPromptProviderError(ProDomainError):
    """Raised when the optional Gemini provider is unavailable or returns invalid data."""


class HumanoidPipelineNotAvailableError(ProDomainError):
    """Raised when the B2 `game_humanoid` pipeline is requested before Phase B2."""


__all__ = [
    "ProDomainError",
    "ProValidationError",
    "ProEngineUnavailableError",
    "ProBlenderError",
    "ProPromptProviderError",
    "HumanoidPipelineNotAvailableError",
]
