"""Backend interface: read memory, describe the backend, close it. Nothing else."""

from __future__ import annotations

from typing import Any, Protocol, runtime_checkable


@runtime_checkable
class MemoryBackend(Protocol):
    """A read-only source of target memory bytes.

    There are deliberately no write, erase, flash, reset or halt methods in
    this interface. Both backends implement only what is declared here.
    """

    backend_name: str
    is_mock: bool

    def read(self, address: int, length: int) -> bytes:
        """Return exactly ``length`` bytes starting at ``address``."""
        ...

    def status(self) -> dict[str, Any]:
        """Return backend metadata without connecting to any probe."""
        ...

    def describe(self) -> dict[str, Any]:
        """Return backend metadata; a hardware backend may connect here."""
        ...

    def close(self) -> None:
        """Release any hardware session; safe to call more than once."""
        ...
