"""Bounded sampling tests (short durations so the suite stays fast)."""

from __future__ import annotations

import unittest
from unittest import mock

from stm32_probe_mcp.errors import InvalidArgumentError, UnknownSymbolError
from stm32_probe_mcp.service import (
    DEFAULT_SAMPLE_DURATION_MS,
    DEFAULT_SAMPLE_PERIOD_MS,
    MAX_SAMPLE_DURATION_MS,
    MAX_SAMPLE_PERIOD_MS,
    MAX_SAMPLES,
)

from tests.support import make_service, triangle


class SampleSymbolTests(unittest.TestCase):
    def test_series_is_deterministic_and_summarized(self) -> None:
        service, _ = make_service()
        for _ in range(3):
            service.read_symbol("g_base", "int32")  # advance to tick 3
        result = service.sample_symbol("g_pos", "int32", period_ms=20, duration_ms=90)
        count = result["count"]
        self.assertGreaterEqual(count, 1)
        self.assertLessEqual(count, 90 // 20 + 1)
        self.assertEqual(count, len(result["values"]))
        self.assertEqual(count, len(result["timestamps_ms"]))

        expected = [triangle(3 + index) for index in range(count)]
        self.assertEqual(result["values"], expected)
        self.assertEqual(
            result["summary"],
            {
                "count": count,
                "min": min(expected),
                "max": max(expected),
                "first": expected[0],
                "last": expected[-1],
            },
        )
        self.assertEqual(result["symbol"], "g_pos")
        self.assertEqual(result["format"], "int32")
        self.assertEqual(result["period_ms"], 20)
        self.assertEqual(result["duration_ms"], 90)
        self.assertIs(result["is_mock"], True)
        self.assertEqual(result["sample_cap"], MAX_SAMPLES)
        self.assertFalse(result["sample_cap_reached"])

        stamps = result["timestamps_ms"]
        self.assertLess(stamps[0], 50.0)
        self.assertTrue(all(second >= first for first, second in zip(stamps, stamps[1:])))
        self.assertLess(stamps[-1], 90.0 + 50.0)
        self.assertLess(result["elapsed_ms"], 2000.0)

    def test_array_sampling_reads_only_the_first_element(self) -> None:
        service, _ = make_service()
        result = service.sample_symbol("g_history", "uint8", period_ms=20, duration_ms=70)
        count = result["count"]
        self.assertGreaterEqual(count, 1)
        self.assertLessEqual(count, 70 // 20 + 1)
        self.assertEqual(result["values"], [tick & 0xFF for tick in range(count)])
        self.assertEqual(result["symbol_size"], 16)
        self.assertEqual(result["summary"]["first"], 0)
        self.assertEqual(result["summary"]["last"], result["values"][-1])

    def test_negative_signed_values_are_summarized(self) -> None:
        service, _ = make_service()
        result = service.sample_symbol("g_err", "int32", period_ms=20, duration_ms=50)
        count = result["count"]
        expected = [triangle(index) - 250 for index in range(count)]
        self.assertEqual(result["values"], expected)
        self.assertEqual(result["summary"]["min"], min(expected))
        self.assertEqual(result["summary"]["max"], max(expected))
        self.assertLessEqual(result["summary"]["max"], 0)

    def test_single_sample_is_allowed_for_long_periods(self) -> None:
        service, _ = make_service()
        result = service.sample_symbol("g_pos", "int32", period_ms=60000, duration_ms=1)
        self.assertEqual(result["count"], 1)
        self.assertEqual(result["values"], [0])
        self.assertEqual(len(result["timestamps_ms"]), 1)
        self.assertGreaterEqual(result["timestamps_ms"][0], 0.0)
        self.assertLess(result["timestamps_ms"][0], 50.0)
        self.assertEqual(result["summary"], {"count": 1, "min": 0, "max": 0, "first": 0, "last": 0})
        self.assertEqual(result["sample_cap"], 1000)
        self.assertFalse(result["sample_cap_reached"])
        self.assertLess(result["elapsed_ms"], 1000.0)

    def test_each_numeric_format_is_supported(self) -> None:
        expected = {
            "uint8": 0,
            "int8": 0,
            "uint16": (-187) & 0xFFFF,
            "int16": -187,
            "uint32": 0,
            "int32": 0,
            "float32": 25.0,
        }
        for fmt, value in expected.items():
            with self.subTest(format=fmt):
                service, _ = make_service()
                symbol = "g_temp" if fmt == "float32" else "g_pos"
                if fmt in ("uint8", "int8"):
                    symbol = "g_flags"
                if fmt in ("uint16", "int16"):
                    symbol = "g_pwm"
                result = service.sample_symbol(symbol, fmt, period_ms=10, duration_ms=1)
                self.assertEqual(result["values"], [value])

    def test_validation_rejects_out_of_range_arguments(self) -> None:
        service, _ = make_service()
        bad_kwargs = [
            {"period_ms": 0},
            {"period_ms": -1},
            {"period_ms": MAX_SAMPLE_PERIOD_MS + 1},
            {"period_ms": True},
            {"period_ms": "20"},
            {"period_ms": 1.5},
            {"duration_ms": 0},
            {"duration_ms": -1},
            {"duration_ms": MAX_SAMPLE_DURATION_MS + 1},
            {"duration_ms": True},
            {"duration_ms": "100"},
        ]
        for kwargs in bad_kwargs:
            with self.subTest(kwargs=kwargs):
                with self.assertRaises(InvalidArgumentError):
                    service.sample_symbol("g_pos", "int32", **kwargs)  # type: ignore[arg-type]

        with self.assertRaises(UnknownSymbolError):
            service.sample_symbol("not_a_symbol")
        with self.assertRaises(InvalidArgumentError) as caught:
            service.sample_symbol("g_pos", "hex")
        self.assertIn("numeric formats only", str(caught.exception))
        with self.assertRaises(InvalidArgumentError):
            service.sample_symbol("g_pos", "float64")
        with self.assertRaises(InvalidArgumentError) as caught:
            service.sample_symbol("g_flags", "uint32")
        self.assertIn("narrower format", str(caught.exception))

        # Rejected calls are cheap and must not have consumed a sample/tick.
        self.assertEqual(service.read_symbol("g_pos", "int32")["values"], [0])

    def test_sample_cap_stops_the_loop_early(self) -> None:
        service, _ = make_service()
        with mock.patch("stm32_probe_mcp.service.MAX_SAMPLES", 5):
            result = service.sample_symbol("g_pos", "int32", period_ms=10, duration_ms=5000)
        self.assertEqual(result["count"], 5)
        self.assertEqual(result["sample_cap"], 5)
        self.assertTrue(result["sample_cap_reached"])
        self.assertEqual(result["values"], [triangle(index) for index in range(5)])
        self.assertLess(result["elapsed_ms"], 2500.0)
        self.assertEqual(len(result["timestamps_ms"]), 5)

    def test_defaults_are_the_documented_bounded_values(self) -> None:
        self.assertEqual(DEFAULT_SAMPLE_PERIOD_MS, 100)
        self.assertEqual(DEFAULT_SAMPLE_DURATION_MS, 1000)
        self.assertEqual(MAX_SAMPLE_DURATION_MS, 10_000)
        self.assertEqual(MAX_SAMPLES, 1000)
        self.assertEqual(MAX_SAMPLE_PERIOD_MS, 60_000)


if __name__ == "__main__":
    unittest.main()
