"""Optional pyOCD backend: read target memory through ST-Link/SWD without halting.

Connection is lazy (first tool call) and happens once. The session options and
the calls in this module were checked against pyOCD 0.46.1 sources:

* ``connect_mode='attach'`` skips the default halt-on-connect step.
* ``auto_unlock=False`` prevents pyOCD from erasing a read-protected target to
  unlock it (the default is True).
* ``resume_on_disconnect=False`` stops ``session.close()`` from resuming a core.
* ``cache.enable_memory=False`` makes each read go to the target instead of a
  cached value, which matters for sampling.
* ``dap_protocol='swd'`` selects Serial Wire Debug for ST-Link probes.

This module never calls write, erase, flash-program, reset or halt operations.
It has NOT been validated against real hardware in v0.1.0; see docs/HARDWARE.md.
Attaching a debugger can still perturb timing of a running target.
"""

from __future__ import annotations

import logging
import threading
from typing import Any

from ..errors import (
    BackendReadError,
    BackendUnavailableError,
    InvalidArgumentError,
)

LOG = logging.getLogger(__name__)


class PyocdBackend:
    """Read-only pyOCD session to a real probe. Requires the optional ``pyocd``."""

    backend_name = "pyocd"
    is_mock = False

    def __init__(
        self,
        target: str = "stm32f103rc",
        frequency: int = 1_000_000,
        probe_id: str | None = None,
    ) -> None:
        if not isinstance(target, str) or not target.strip():
            raise InvalidArgumentError("target must be a non-empty pyOCD target name")
        if (
            not isinstance(frequency, int)
            or isinstance(frequency, bool)
            or frequency <= 0
        ):
            raise InvalidArgumentError("frequency must be a positive integer (Hz)")
        self.target = target.strip()
        self.frequency = frequency
        self.probe_id = probe_id or None
        self._session: Any | None = None
        self._lock = threading.Lock()

    def _connect_locked(self) -> Any:
        if self._session is not None:
            return self._session

        try:
            from pyocd.core.helpers import ConnectHelper
        except ImportError as exc:
            raise BackendUnavailableError(
                "pyOCD is not installed. Install the hardware extra with "
                "`pip install -e \".[hardware]\"` (or `pip install pyocd`), "
                "or use --backend mock."
            ) from exc

        options = {
            "target_override": self.target,
            "frequency": self.frequency,
            "connect_mode": "attach",
            "auto_unlock": False,
            "resume_on_disconnect": False,
            "cache.enable_memory": False,
            "dap_protocol": "swd",
        }
        try:
            session = ConnectHelper.session_with_chosen_probe(
                blocking=False,
                return_first=True,
                unique_id=self.probe_id,
                auto_open=False,
                options=options,
            )
        except Exception as exc:  # pyOCD raises several probe-specific types.
            raise BackendUnavailableError(
                "pyOCD could not enumerate debug probes: "
                f"{type(exc).__name__}: {exc}"
            ) from exc

        if session is None:
            raise BackendUnavailableError(
                "no pyOCD-compatible debug probe found. Check that the ST-Link is "
                "plugged in, its USB driver is installed, and the probe is not in "
                "use by another debugger; run `pyocd list`, or use --backend mock."
            )

        try:
            session.open()
        except Exception as exc:
            try:
                session.close()
            except Exception:  # best-effort cleanup of a partially opened session
                LOG.debug("error while closing a failed pyOCD session", exc_info=True)
            raise BackendUnavailableError(
                f"pyOCD could not connect to target {self.target!r}: "
                f"{type(exc).__name__}: {exc}. Check SWD wiring, target power, "
                "--target and --frequency."
            ) from exc

        self._session = session
        return session

    def read(self, address: int, length: int) -> bytes:
        with self._lock:
            session = self._connect_locked()
            try:
                raw = session.target.read_memory_block8(address, length)
            except Exception as exc:
                raise BackendReadError(
                    f"pyOCD memory read failed at 0x{address:08x} "
                    f"({length} bytes): {type(exc).__name__}: {exc}"
                ) from exc
        return bytes(int(byte) & 0xFF for byte in raw)

    def status(self) -> dict[str, Any]:
        """Metadata only: does not open the probe."""
        return {
            "backend": "pyocd",
            "mode": "hardware",
            "is_mock": False,
            "target": self.target,
            "frequency_hz": self.frequency,
            "notice": (
                "pyOCD/SWD backend (read-only). It connects lazily; attaching can "
                "perturb a running target."
            ),
        }

    def describe(self) -> dict[str, Any]:
        with self._lock:
            session = self._connect_locked()
        board = getattr(session, "board", None)
        target = getattr(board, "target_type", None) or self.target
        return {
            "backend": "pyocd",
            "mode": "hardware",
            "is_mock": False,
            "target": target,
            "frequency_hz": self.frequency,
            "notice": (
                "LIVE: read through pyOCD/SWD. Read-only; reading can still "
                "perturb a running target."
            ),
        }

    def close(self) -> None:
        with self._lock:
            session = self._session
            self._session = None
        if session is None:
            return
        try:
            # resume_on_disconnect=False is in the session options, so this does
            # not resume a core that was halted before we connected.
            session.close()
        except Exception:
            LOG.warning("error while closing pyOCD session", exc_info=True)
