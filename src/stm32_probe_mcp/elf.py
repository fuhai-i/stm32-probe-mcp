"""ELF symbol table access and read-only initial memory image (via pyelftools)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from elftools.common.exceptions import ELFError
from elftools.elf.constants import SH_FLAGS
from elftools.elf.elffile import ELFFile

from .errors import ElfFormatError

ADDRESS_SPACE_SIZE = 0x1_0000_0000


@dataclass(frozen=True)
class Symbol:
    """One allocated data object from the ELF symbol table."""

    name: str
    address: int
    size: int
    sym_type: str
    section: str
    binding: str

    @property
    def address_hex(self) -> str:
        return f"0x{self.address:08x}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "address": self.address_hex,
            "size": self.size,
            "type": self.sym_type,
            "section": self.section,
            "binding": self.binding,
        }


@dataclass(frozen=True)
class _Segment:
    vaddr: int
    memsz: int
    data: bytes


class ElfSymbols:
    """Read-only view of a firmware ELF's allocated data symbols.

    Only ``STT_OBJECT`` symbols with a non-zero size and an address in an
    allocated section are kept. Functions, debug-only symbols and undefined
    symbols are not variables and are ignored.
    """

    def __init__(
        self,
        path: Path,
        symbols: tuple[Symbol, ...],
        segments: tuple[_Segment, ...],
    ) -> None:
        self.path = path
        self._segments = segments
        self._symbols = tuple(sorted(symbols, key=lambda s: (s.address, s.name)))
        self._by_name = {symbol.name: symbol for symbol in self._symbols}

    @classmethod
    def from_file(cls, path: str | Path) -> "ElfSymbols":
        resolved = Path(path).expanduser().resolve()
        try:
            handle = resolved.open("rb")
        except OSError as exc:
            raise ElfFormatError(f"cannot open ELF file {resolved}: {exc}") from exc

        try:
            with handle:
                try:
                    elf = ELFFile(handle)
                except ELFError as exc:
                    raise ElfFormatError(f"not a valid ELF file: {resolved} ({exc})") from exc

                symtab = next(
                    (s for s in elf.iter_sections() if s["sh_type"] == "SHT_SYMTAB"),
                    None,
                )
                if symtab is None:
                    raise ElfFormatError(
                        f"no ELF symbol table (.symtab) in {resolved}; "
                        "build the firmware unstripped and pass that ELF"
                    )

                symbols: list[Symbol] = []
                for entry in symtab.iter_symbols():
                    name = entry.name
                    if not name:
                        continue
                    info = entry["st_info"]
                    if info["type"] != "STT_OBJECT":
                        continue
                    binding = info["bind"]
                    size = int(entry["st_size"])
                    if size <= 0:
                        continue
                    section_index = entry["st_shndx"]
                    if not isinstance(section_index, int):
                        # SHN_UNDEF / SHN_ABS / SHN_COMMON: not a linked RAM/ROM address.
                        continue
                    if not 0 <= section_index < elf.num_sections():
                        continue
                    section = elf.get_section(section_index)
                    if not (int(section["sh_flags"]) & SH_FLAGS.SHF_ALLOC):
                        continue
                    address = int(entry["st_value"])
                    if address == 0 or address + size > ADDRESS_SPACE_SIZE:
                        continue
                    symbols.append(
                        Symbol(
                            name=name,
                            address=address,
                            size=size,
                            sym_type="OBJECT",
                            section=str(section.name),
                            binding=binding.removeprefix("STB_"),
                        )
                    )

                # Keep one entry per name. Prefer a global/weak definition over a
                # local one when a toolchain emits both.
                chosen: dict[str, Symbol] = {}
                for symbol in symbols:
                    previous = chosen.get(symbol.name)
                    if previous is None or (
                        previous.binding == "LOCAL" and symbol.binding != "LOCAL"
                    ):
                        chosen[symbol.name] = symbol

                segments: list[_Segment] = []
                for segment in elf.iter_segments():
                    if segment["p_type"] != "PT_LOAD":
                        continue
                    data = segment.data()
                    memsz = int(segment["p_memsz"])
                    if memsz <= 0:
                        continue
                    segments.append(
                        _Segment(
                            vaddr=int(segment["p_vaddr"]),
                            memsz=memsz,
                            data=bytes(data[:memsz]),
                        )
                    )
        except ELFError as exc:
            raise ElfFormatError(f"failed to parse ELF file {resolved}: {exc}") from exc

        return cls(resolved, tuple(chosen.values()), tuple(segments))

    def __len__(self) -> int:
        return len(self._symbols)

    def __iter__(self) -> Iterator[Symbol]:
        return iter(self._symbols)

    def find(self, name: str) -> Symbol | None:
        return self._by_name.get(name)

    def read_initial(self, address: int, length: int) -> bytes:
        """Return ELF load-image bytes for a range; uncovered bytes read as zero.

        PT_LOAD data is placed at its virtual address (for RAM segments that is
        the address the startup code copies it to). BSS-style zero-fill areas
        and unmapped gaps therefore come back as zero bytes.
        """
        if length < 0 or address < 0 or address + length > ADDRESS_SPACE_SIZE:
            raise ValueError("range is outside the 32-bit address space")
        out = bytearray(length)
        end = address + length
        for segment in self._segments:
            seg_start = segment.vaddr
            seg_end = segment.vaddr + segment.memsz
            overlap_start = max(address, seg_start)
            overlap_end = min(end, seg_end)
            if overlap_start >= overlap_end:
                continue
            src_start = overlap_start - seg_start
            src_end = min(overlap_end - seg_start, len(segment.data))
            if src_start < src_end:
                out[overlap_start - address : overlap_start - address + (src_end - src_start)] = (
                    segment.data[src_start:src_end]
                )
        return bytes(out)
