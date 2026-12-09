"""Hermes memory provider package for luminary-memory.

This package registers luminary-memory as a Hermes ``MemoryProvider`` through the
``hermes_agent.memory_providers`` entry-point group. It is the standalone,
pip-installable integration surface (see ``docs/hermes-integration.md``).
"""

__all__ = ["LuminaryMemoryProvider", "register"]


def __getattr__(name: str):
    """Load the Hermes runtime adapter only when Hermes asks for it."""

    if name == "LuminaryMemoryProvider":
        from .provider import LuminaryMemoryProvider

        return LuminaryMemoryProvider
    raise AttributeError(name)


def register(ctx) -> None:
    """Register the provider with a Hermes plugin context."""

    from .provider import LuminaryMemoryProvider

    try:
        host_llm = ctx.llm  # absent on Hermes builds without the plugin LLM facade
    except Exception:  # noqa: BLE001
        host_llm = None
    ctx.register_memory_provider(LuminaryMemoryProvider(host_llm=host_llm))
