"""ELF symbol table and load-image tests against the committed fixture."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from stm32_probe_mcp.elf import ElfSymbols
from stm32_probe_mcp.errors import ElfFormatError

from tests.support import FIXTURE_ELF, REPO_ROOT, load_symbols

SIMULATED_NAMES = {
    "g_pos",
    "g_err",
    "g_base",
    "g_kp",
    "g_lost",
    "g_flags",
    "g_pwm",
    "g_temp",
    "g_history",
}


class ElfSymbolTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.symbols = load_symbols()

    def test_loads_the_ten_allocated_data_objects(self) -> None:
        names = {symbol.name for symbol in self.symbols}
        self.assertEqual(len(self.symbols), 10)
        self.assertEqual(names, SIMULATED_NAMES | {"g_lut"})

    def test_functions_are_not_listed_as_variables(self) -> None:
        self.assertIsNone(self.symbols.find("demo_fw_entry"))
        self.assertTrue(all(symbol.sym_type == "OBJECT" for symbol in self.symbols))

    def test_symbol_metadata_comes_from_the_elf(self) -> None:
        pos = self.symbols.find("g_pos")
        assert pos is not None
        self.assertEqual(pos.size, 4)
        self.assertEqual(pos.sym_type, "OBJECT")
        self.assertEqual(pos.binding, "GLOBAL")
        self.assertEqual(pos.section, ".bss")
        self.assertGreaterEqual(pos.address, 0x20000000)
        self.assertLess(pos.address, 0x20010000)
        self.assertEqual(pos.address_hex, f"0x{pos.address:08x}")

        history = self.symbols.find("g_history")
        assert history is not None
        self.assertEqual(history.size, 16)

        lut = self.symbols.find("g_lut")
        assert lut is not None
        self.assertEqual(lut.size, 16)
        self.assertEqual(lut.section, ".rodata")
        self.assertGreaterEqual(lut.address, 0x08000000)
        self.assertLess(lut.address, 0x08010000)

    def test_names_are_unique_and_lookup_is_exact(self) -> None:
        names = [symbol.name for symbol in self.symbols]
        self.assertEqual(len(names), len(set(names)))
        self.assertIsNotNone(self.symbols.find("g_pos"))
        self.assertIsNone(self.symbols.find("g_pos".upper()))
        self.assertIsNone(self.symbols.find("does_not_exist"))

    def test_initial_image_contains_the_constant_lut(self) -> None:
        lut = self.symbols.find("g_lut")
        assert lut is not None
        raw = self.symbols.read_initial(lut.address, lut.size)
        self.assertEqual(raw, bytes.fromhex("4433221188776655ccbbaa9900ffeedd"))

    def test_initial_image_zero_fills_uncovered_bytes(self) -> None:
        self.assertEqual(self.symbols.read_initial(0x2000_FF00, 4), b"\x00\x00\x00\x00")
        self.assertEqual(self.symbols.read_initial(0, 0), b"")
        with self.assertRaises(ValueError):
            self.symbols.read_initial(0x1_0000_0000, 1)

    def test_missing_file_is_reported_as_elf_error(self) -> None:
        with self.assertRaises(ElfFormatError) as caught:
            ElfSymbols.from_file(FIXTURE_ELF.with_name("no-such-file.elf"))
        self.assertIn("cannot open ELF file", str(caught.exception))

    def test_non_elf_file_is_reported_as_elf_error(self) -> None:
        with tempfile.TemporaryDirectory(dir=REPO_ROOT) as directory:
            bad = Path(directory) / "not_an_elf.bin"
            bad.write_bytes(b"this is not an ELF file\n")
            with self.assertRaises(ElfFormatError) as caught:
                ElfSymbols.from_file(bad)
        self.assertIn("not a valid ELF file", str(caught.exception))

    def test_committed_fixture_exists(self) -> None:
        self.assertTrue(FIXTURE_ELF.is_file(), FIXTURE_ELF)
        self.assertGreater(FIXTURE_ELF.stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()
