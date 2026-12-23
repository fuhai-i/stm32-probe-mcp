"""pyOCD backend wiring tests using a fake pyocd module (NO hardware needed).

These tests verify our own connect options and error handling. They do not
exercise pyOCD itself and say nothing about success on a real ST-Link/target.
"""

from __future__ import annotations

import sys
import types
import unittest
from contextlib import contextmanager
from types import SimpleNamespace
from unittest import mock

from stm32_probe_mcp.backends.pyocd import PyocdBackend
from stm32_probe_mcp.errors import (
    BackendReadError,
    BackendUnavailableError,
    InvalidArgumentError,
)


@contextmanager
def fake_pyocd(connect_helper: object):
    pyocd = types.ModuleType("pyocd")
    core = types.ModuleType("pyocd.core")
    helpers = types.ModuleType("pyocd.core.helpers")
    helpers.ConnectHelper = connect_helper  # type: ignore[attr-defined]
    pyocd.core = core  # type: ignore[attr-defined]
    core.helpers = helpers  # type: ignore[attr-defined]
    with mock.patch.dict(
        sys.modules,
        {"pyocd": pyocd, "pyocd.core": core, "pyocd.core.helpers": helpers},
    ):
        yield


class FakeTarget:
    def __init__(self) -> None:
        self.reads: list[tuple[int, int]] = []
        self.fail_with: Exception | None = None

    def read_memory_block8(self, address: int, length: int) -> list[int]:
        self.reads.append((address, length))
        if self.fail_with is not None:
            raise self.fail_with
        return [(address + index) & 0xFF for index in range(length)]


class FakeSession:
    def __init__(self) -> None:
        self.target = FakeTarget()
        self.board = SimpleNamespace(target_type="stm32f103rc")
        self.open_calls = 0
        self.close_calls = 0
        self.open_error: Exception | None = None

    def open(self) -> None:
        self.open_calls += 1
        if self.open_error is not None:
            raise self.open_error

    def close(self) -> None:
        self.close_calls += 1


class FakeConnectHelper:
    def __init__(self, result: object) -> None:
        self.result = result
        self.calls: list[dict[str, object]] = []

    def session_with_chosen_probe(self, **kwargs: object) -> object:
        self.calls.append(kwargs)
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class PyocdBackendTests(unittest.TestCase):
    def test_connect_is_lazy_once_and_uses_non_halting_options(self) -> None:
        session = FakeSession()
        helper = FakeConnectHelper(session)
        backend = PyocdBackend(target="stm32f103rc", frequency=4_000_000, probe_id="ABC123")

        with fake_pyocd(helper):
            self.assertEqual(helper.calls, [])
            status = backend.status()
            self.assertEqual(status["backend"], "pyocd")
            self.assertEqual(status["mode"], "hardware")
            self.assertIs(status["is_mock"], False)
            self.assertEqual(status["target"], "stm32f103rc")
            self.assertEqual(status["frequency_hz"], 4_000_000)
            # status() must not enumerate or open a probe.
            self.assertEqual(helper.calls, [])
            self.assertEqual(session.open_calls, 0)

            self.assertEqual(backend.read(0x20000000, 4), bytes([0x00, 0x01, 0x02, 0x03]))
            self.assertEqual(len(helper.calls), 1)
            kwargs = helper.calls[0]
            self.assertEqual(kwargs["blocking"], False)
            self.assertEqual(kwargs["return_first"], True)
            self.assertEqual(kwargs["unique_id"], "ABC123")
            self.assertEqual(kwargs["auto_open"], False)
            self.assertEqual(
                kwargs["options"],
                {
                    "target_override": "stm32f103rc",
                    "frequency": 4_000_000,
                    "connect_mode": "attach",
                    "auto_unlock": False,
                    "resume_on_disconnect": False,
                    "cache.enable_memory": False,
                    "dap_protocol": "swd",
                },
            )
            self.assertEqual(session.open_calls, 1)

            # A second read reuses the same session.
            self.assertEqual(backend.read(0x20000010, 2), bytes([0x10, 0x11]))
            self.assertEqual(len(helper.calls), 1)
            self.assertEqual(session.open_calls, 1)
            self.assertEqual(session.target.reads, [(0x20000000, 4), (0x20000010, 2)])

            info = backend.describe()
            self.assertEqual(info["backend"], "pyocd")
            self.assertEqual(info["mode"], "hardware")
            self.assertIs(info["is_mock"], False)
            self.assertEqual(info["target"], "stm32f103rc")  # from session.board.target_type
            self.assertEqual(info["frequency_hz"], 4_000_000)
            self.assertIn("LIVE", info["notice"])
            self.assertEqual(len(helper.calls), 1)

            backend.close()
            self.assertEqual(session.close_calls, 1)
            backend.close()
            self.assertEqual(session.close_calls, 1)

            # After an explicit close the next read opens a fresh session.
            backend.read(0x20000000, 1)
            self.assertEqual(len(helper.calls), 2)
            self.assertEqual(session.open_calls, 2)
            backend.close()
            self.assertEqual(session.close_calls, 2)

    def test_no_probe_is_a_clear_error_and_status_still_works(self) -> None:
        helper = FakeConnectHelper(None)
        backend = PyocdBackend()
        with fake_pyocd(helper):
            self.assertEqual(backend.status()["target"], "stm32f103rc")
            with self.assertRaises(BackendUnavailableError) as caught:
                backend.read(0x20000000, 4)
            message = str(caught.exception)
            self.assertIn("no pyOCD-compatible debug probe found", message)
            self.assertIn("pyocd list", message)
            self.assertIn("--backend mock", message)
            with self.assertRaises(BackendUnavailableError):
                backend.describe()
            backend.close()

    def test_missing_pyocd_package_is_a_clear_error(self) -> None:
        backend = PyocdBackend()
        with mock.patch.dict(sys.modules, {"pyocd": None, "pyocd.core.helpers": None}):
            with self.assertRaises(BackendUnavailableError) as caught:
                backend.read(0x20000000, 4)
        message = str(caught.exception)
        self.assertIn("pyOCD is not installed", message)
        self.assertIn("[hardware]", message)
        self.assertIn("--backend mock", message)

    def test_probe_enumeration_failure_is_wrapped(self) -> None:
        helper = FakeConnectHelper(RuntimeError("USB access denied"))
        backend = PyocdBackend()
        with fake_pyocd(helper):
            with self.assertRaises(BackendUnavailableError) as caught:
                backend.read(0x20000000, 4)
        self.assertIn("could not enumerate debug probes", str(caught.exception))
        self.assertIn("USB access denied", str(caught.exception))

    def test_open_failure_is_wrapped_cleaned_up_and_retryable(self) -> None:
        session = FakeSession()
        session.open_error = RuntimeError("SWD DP IDCODE mismatch")
        helper = FakeConnectHelper(session)
        backend = PyocdBackend()
        with fake_pyocd(helper):
            with self.assertRaises(BackendUnavailableError) as caught:
                backend.read(0x20000000, 4)
            message = str(caught.exception)
            self.assertIn("could not connect to target", message)
            self.assertIn("SWD DP IDCODE mismatch", message)
            self.assertGreaterEqual(session.close_calls, 1)
            self.assertEqual(session.target.reads, [])

            session.open_error = None
            self.assertEqual(backend.read(0x20000000, 1), bytes([0x00]))
            self.assertEqual(session.open_calls, 2)
            backend.close()

    def test_read_failure_is_wrapped_with_address(self) -> None:
        session = FakeSession()
        session.target.fail_with = ValueError("transfer fault")
        helper = FakeConnectHelper(session)
        backend = PyocdBackend()
        with fake_pyocd(helper):
            with self.assertRaises(BackendReadError) as caught:
                backend.read(0x20000010, 4)
            message = str(caught.exception)
            self.assertIn("0x20000010", message)
            self.assertIn("transfer fault", message)
            self.assertIn("4 bytes", message)
            backend.close()

    def test_constructor_validates_target_and_frequency(self) -> None:
        self.assertEqual(PyocdBackend(probe_id="").probe_id, None)
        for bad_target in ("", "   ", None, 123):
            with self.subTest(bad_target=bad_target):
                with self.assertRaises(InvalidArgumentError):
                    PyocdBackend(target=bad_target)  # type: ignore[arg-type]
        for bad_frequency in (0, -1, True, 1.5, "1000000", None):
            with self.subTest(bad_frequency=bad_frequency):
                with self.assertRaises(InvalidArgumentError):
                    PyocdBackend(frequency=bad_frequency)  # type: ignore[arg-type]

    def test_backend_public_surface_is_read_only(self) -> None:
        backend = PyocdBackend()
        public_callables = {
            name for name in dir(backend) if not name.startswith("_") and callable(getattr(backend, name))
        }
        self.assertEqual(public_callables, {"read", "describe", "status", "close"})
        backend.close()


if __name__ == "__main__":
    unittest.main()
