"""Mock backend + service tests: deterministic values, formats, limits, errors."""

from __future__ import annotations

import math
import struct
import unittest
from pathlib import Path

from stm32_probe_mcp.backends import MockBackend
from stm32_probe_mcp.elf import ElfSymbols
from stm32_probe_mcp.errors import (
    InvalidArgumentError,
    MockFixtureError,
    UnknownSymbolError,
)
from stm32_probe_mcp.service import (
    DEFAULT_LIST_LIMIT,
    MAX_LIST_LIMIT,
    MAX_READ_BYTES,
    MAX_SAMPLE_DURATION_MS,
    MAX_SAMPLE_PERIOD_MS,
    MAX_SAMPLES,
    MAX_SYMBOL_ELEMENTS,
    ProbeService,
)

from tests.support import load_symbols, make_service, triangle


class MockBackendTests(unittest.TestCase):
    def test_probe_info_is_clearly_marked_mock(self) -> None:
        service, _backend = make_service()
        info = service.probe_info()
        self.assertEqual(info["backend"], "mock")
        self.assertEqual(info["mode"], "mock")
        self.assertIs(info["is_mock"], True)
        self.assertIs(info["read_only"], True)
        self.assertEqual(info["target"], "mock-demo")
        self.assertEqual(info["symbol_count"], 10)
        self.assertTrue(info["elf"].endswith("demo_firmware.elf"))
        self.assertIn("MOCK", info["notice"])

    def test_g_pos_follows_a_deterministic_triangle_sweep(self) -> None:
        service, _backend = make_service()
        values = [service.read_symbol("g_pos", "int32")["values"][0] for _ in range(42)]
        self.assertEqual(values, [triangle(tick) for tick in range(42)])
        self.assertEqual(values[0], 0)
        self.assertEqual(values[1], 25)
        self.assertEqual(values[20], 500)
        self.assertEqual(values[21], 475)
        self.assertEqual(values[40], 0)

        # A fresh backend produces the identical series.
        again, _ = make_service()
        repeated = [again.read_symbol("g_pos", "int32")["values"][0] for _ in range(42)]
        self.assertEqual(values, repeated)

    def test_scalar_formats_at_tick_zero(self) -> None:
        expected = {
            ("g_base", "int32"): 120,
            ("g_kp", "int32"): 3,
            ("g_err", "int32"): -250,
            ("g_lost", "uint32"): 0,
            ("g_pwm", "int16"): -187,  # trunc(-250 * 3 / 4) = -187
            ("g_flags", "uint8"): 0,
            ("g_temp", "float32"): 25.0,
        }
        for (name, fmt), value in expected.items():
            with self.subTest(symbol=name, format=fmt):
                service, _ = make_service()
                result = service.read_symbol(name, fmt)
                self.assertEqual(result["values"], [value])
                self.assertEqual(result["format"], fmt)
                self.assertEqual(result["length"], 1)
                self.assertEqual(result["bytes_read"], result["symbol_size"])
                self.assertEqual(result["raw_hex"], bytes.fromhex(result["raw_hex"]).hex())
                self.assertIs(result["is_mock"], True)
                self.assertEqual(result["backend"], "mock")

    def test_unsigned_and_signed_views_of_the_same_bytes(self) -> None:
        service, _ = make_service()
        unsigned = service.read_symbol("g_pwm", "uint16")["values"][0]  # tick 0
        signed = service.read_symbol("g_pwm", "int16")["values"][0]  # tick 1
        self.assertEqual(unsigned, (-187) & 0xFFFF)
        self.assertEqual(signed, int((25 - 250) * 3 / 4))  # tick 1 is -168
        self.assertEqual(service.read_symbol("g_flags", "int8")["values"][0], 2)
        self.assertEqual(service.read_symbol("g_flags", "uint8")["values"][0], 3)

    def test_float32_matches_the_model(self) -> None:
        service, _ = make_service()
        self.assertEqual(service.read_symbol("g_temp", "float32")["values"], [25.0])
        second = service.read_symbol("g_temp", "float32")
        self.assertAlmostEqual(second["values"][0], 25.0 + 2.0 * math.sin(0.25), places=5)
        self.assertEqual(
            second["raw_hex"],
            struct.pack("<f", 25.0 + 2.0 * math.sin(0.25)).hex(),
        )

    def test_lost_counter_and_flags_advance_with_the_tick(self) -> None:
        service, _ = make_service()
        lost = [service.read_symbol("g_lost", "uint32")["values"][0] for _ in range(9)]
        self.assertEqual(lost, [tick // 4 for tick in range(9)])
        self.assertEqual(lost, [0, 0, 0, 0, 1, 1, 1, 1, 2])

        service, _ = make_service()
        flags = [service.read_symbol("g_flags", "uint8")["values"][0] for _ in range(10)]
        self.assertEqual(flags, [tick & 0x07 for tick in range(10)])

    def test_hex_format_returns_one_string_per_byte(self) -> None:
        service, _ = make_service()
        result = service.read_symbol("g_pos", "hex")
        self.assertEqual(result["values"], ["0x00", "0x00", "0x00", "0x00"])
        self.assertEqual(result["format"], "hex")
        self.assertEqual(result["length"], 4)
        self.assertEqual(result["available_elements"], 4)
        self.assertFalse(result["truncated"])

        tick_one = service.read_symbol("g_pos", "hex", 2)
        self.assertEqual(tick_one["values"], ["0x19", "0x00"])
        self.assertTrue(tick_one["truncated"])
        self.assertEqual(tick_one["raw_hex"], "1900")

        lut = service.read_symbol("g_lut", "hex", 4)
        self.assertEqual(lut["values"], ["0x44", "0x33", "0x22", "0x11"])

    def test_history_array_default_and_limited_lengths(self) -> None:
        service, _ = make_service()
        full = service.read_symbol("g_history", "uint8")
        self.assertEqual(full["length"], 16)
        self.assertEqual(full["values"], [(7 * index) & 0xFF for index in range(16)])
        self.assertFalse(full["truncated"])
        self.assertEqual(full["available_elements"], 16)
        self.assertEqual(full["raw_hex"], bytes(full["values"]).hex())

        limited = service.read_symbol("g_history", "uint8", 4)
        self.assertEqual(limited["length"], 4)
        self.assertEqual(limited["values"], [1, 8, 15, 22])
        self.assertTrue(limited["truncated"])
        self.assertEqual(limited["bytes_read"], 4)
        self.assertEqual(limited["raw_hex"], "01080f16")

    def test_history_can_be_read_as_four_little_endian_words(self) -> None:
        service, _ = make_service()
        words = service.read_symbol("g_history", "uint32")
        tick_zero_bytes = bytes((7 * index) & 0xFF for index in range(16))
        self.assertEqual(words["values"], list(struct.unpack("<4I", tick_zero_bytes)))
        self.assertEqual(words["length"], 4)

    def test_lut_falls_back_to_the_elf_image(self) -> None:
        service, _ = make_service()
        result = service.read_symbol("g_lut", "uint32")
        self.assertEqual(result["values"], [0x11223344, 0x55667788, 0x99AABBCC, 0xDDEEFF00])
        self.assertEqual(result["address"], "0x08000014")
        raw = service.read_memory(0x08000014, 8)
        self.assertEqual(raw["hex"], "4433221188776655")
        self.assertEqual(raw["words"], ["0x11223344", "0x55667788"])

    def test_read_symbol_rejects_bad_lengths_and_formats(self) -> None:
        service, _ = make_service()
        for bad_length in (0, -1, 17, MAX_SYMBOL_ELEMENTS + 1, True, "4", 1.5):
            with self.subTest(bad_length=bad_length):
                with self.assertRaises(InvalidArgumentError):
                    service.read_symbol("g_history", "uint8", bad_length)  # type: ignore[arg-type]

        with self.assertRaises(InvalidArgumentError) as caught:
            service.read_symbol("g_pos", "uint32", 2)
        self.assertIn("exceeds", str(caught.exception))

        with self.assertRaises(InvalidArgumentError) as caught:
            service.read_symbol("g_flags", "uint32")
        self.assertIn("narrower format", str(caught.exception))

        with self.assertRaises(InvalidArgumentError) as caught:
            service.read_symbol("g_pos", "float64")
        self.assertIn("unsupported format", str(caught.exception))

        with self.assertRaises(InvalidArgumentError):
            service.read_symbol("g_pos", "int32", -3)

        with self.assertRaises(InvalidArgumentError):
            service.read_symbol("", "uint32")
        with self.assertRaises(InvalidArgumentError):
            service.read_symbol("g_pos", 123)  # type: ignore[arg-type]

    def test_unknown_symbol_is_an_error_and_does_not_advance_the_tick(self) -> None:
        service, _ = make_service()
        with self.assertRaises(UnknownSymbolError) as caught:
            service.read_symbol("no_such_symbol")
        self.assertIn("unknown symbol", str(caught.exception))
        self.assertIn("list_symbols", str(caught.exception))
        # Failed calls never reached the backend, so this is still tick zero.
        self.assertEqual(service.read_symbol("g_pos", "int32")["values"], [0])

    def test_formats_are_case_insensitive_and_reported_normalized(self) -> None:
        service, _ = make_service()
        result = service.read_symbol("g_pos", " INT32 ")
        self.assertEqual(result["format"], "int32")
        self.assertEqual(result["values"], [0])

    def test_read_memory_parsing_words_and_overlay(self) -> None:
        service, _ = make_service()
        symbols = load_symbols()
        pos = symbols.find("g_pos")
        assert pos is not None
        address = pos.address

        first = service.read_memory(address, 4)  # tick 0
        self.assertEqual(first["address"], "0x20000008")
        self.assertEqual(first["length"], 4)
        self.assertEqual(first["hex"], "00000000")
        self.assertEqual(first["words"], ["0x00000000"])
        self.assertEqual(first["padded_bytes"], 0)
        self.assertIs(first["words_little_endian"], True)

        second = service.read_memory("0x20000008", 4)  # tick 1, g_pos = 25
        self.assertEqual(second["hex"], "19000000")
        self.assertEqual(second["words"], ["0x00000019"])

        third = service.read_memory(str(address), 4)  # tick 2, decimal string
        self.assertEqual(third["hex"], "32000000")
        self.assertEqual(third["words"], ["0x00000032"])

        # Tick 3: g_pos = 75 and the first byte of g_history = 3. Both belong to
        # the same simulated state even though the read spans two symbols.
        fifth = service.read_memory(address, 5)
        self.assertEqual(fifth["hex"], "4b00000003")
        self.assertEqual(fifth["words"], ["0x0000004b", "0x00000003"])
        self.assertEqual(fifth["padded_bytes"], 3)

    def test_read_memory_rejects_invalid_lengths_addresses_and_wraps(self) -> None:
        service, _ = make_service()
        for bad_length in (0, -1, MAX_READ_BYTES + 1, 10_000, True, "4", 1.5):
            with self.subTest(bad_length=bad_length):
                with self.assertRaises(InvalidArgumentError):
                    service.read_memory(0x20000000, bad_length)  # type: ignore[arg-type]

        for bad_address in (-1, 0x1_0000_0000, "0xZZ", "", "  ", 1.5, None, True):
            with self.subTest(bad_address=bad_address):
                with self.assertRaises(InvalidArgumentError):
                    service.read_memory(bad_address)  # type: ignore[arg-type]

        with self.assertRaises(InvalidArgumentError) as caught:
            service.read_memory(0xFFFF_FFFF, 2)
        self.assertIn("crosses the end", str(caught.exception))

        # The last byte of the address space is still a valid single-byte read.
        last = service.read_memory(0xFFFF_FFFF, 1)
        self.assertEqual(last["address"], "0xffffffff")
        self.assertEqual(last["hex"], "00")
        self.assertEqual(last["words"], ["0x00000000"])
        self.assertEqual(last["padded_bytes"], 3)

    def test_list_symbols_query_limit_and_validation(self) -> None:
        service, _ = make_service()
        everything = service.list_symbols()
        self.assertEqual(everything["total_matches"], 10)
        self.assertEqual(everything["returned"], 10)
        self.assertEqual(everything["limit"], DEFAULT_LIST_LIMIT)
        self.assertFalse(everything["truncated"])
        self.assertEqual(everything["backend"], "mock")
        expected_keys = {"name", "address", "size", "type", "section", "binding"}
        for symbol in everything["symbols"]:
            self.assertEqual(set(symbol), expected_keys)
            self.assertEqual(symbol["type"], "OBJECT")
        addresses = [int(symbol["address"], 16) for symbol in everything["symbols"]]
        self.assertEqual(addresses, sorted(addresses))

        pos = service.list_symbols("POS")
        self.assertEqual([symbol["name"] for symbol in pos["symbols"]], ["g_pos"])
        self.assertEqual(pos["total_matches"], 1)
        self.assertEqual(pos["symbols"][0]["size"], 4)

        self.assertEqual(service.list_symbols("g_")["total_matches"], 10)
        self.assertEqual(service.list_symbols("g_lu")["total_matches"], 1)
        nothing = service.list_symbols("zzzz")
        self.assertEqual(nothing["total_matches"], 0)
        self.assertEqual(nothing["returned"], 0)
        self.assertFalse(nothing["truncated"])

        page = service.list_symbols("g_", 3)
        self.assertEqual(page["returned"], 3)
        self.assertEqual(page["total_matches"], 10)
        self.assertTrue(page["truncated"])
        self.assertEqual(service.list_symbols("g_", MAX_LIST_LIMIT)["returned"], 10)

        for bad_limit in (0, -1, MAX_LIST_LIMIT + 1, True, "5", 2.5):
            with self.subTest(bad_limit=bad_limit):
                with self.assertRaises(InvalidArgumentError):
                    service.list_symbols("g_", bad_limit)  # type: ignore[arg-type]
        with self.assertRaises(InvalidArgumentError):
            service.list_symbols(123)  # type: ignore[arg-type]

    def test_list_symbols_does_not_advance_the_mock_tick(self) -> None:
        service, _ = make_service()
        service.list_symbols()
        service.list_symbols("g_pos")
        self.assertEqual(service.read_symbol("g_pos", "int32")["values"], [0])

    def test_mock_rejects_an_elf_without_the_demo_symbols(self) -> None:
        foreign = ElfSymbols(Path("foreign.elf"), (), ())
        with self.assertRaises(MockFixtureError) as caught:
            MockBackend(foreign)
        self.assertIn("only simulates the bundled demo fixture", str(caught.exception))

    def test_backend_public_surface_is_read_only(self) -> None:
        _service, backend = make_service()
        public_callables = {
            name for name in dir(backend) if not name.startswith("_") and callable(getattr(backend, name))
        }
        self.assertEqual(public_callables, {"read", "describe", "status", "close"})

    def test_documented_limits(self) -> None:
        self.assertEqual(MAX_READ_BYTES, 256)
        self.assertEqual(MAX_SAMPLE_DURATION_MS, 10_000)
        self.assertEqual(MAX_SAMPLES, 1000)
        self.assertEqual(MAX_SAMPLE_PERIOD_MS, 60_000)
        self.assertEqual(MAX_SYMBOL_ELEMENTS, 256)


if __name__ == "__main__":
    unittest.main()
