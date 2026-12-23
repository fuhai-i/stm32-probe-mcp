"""Expected, user-facing errors raised by the library and MCP tools."""


class ProbeError(Exception):
    """Base class for errors that should be reported without a traceback."""


class ElfFormatError(ProbeError):
    """The ELF file is missing, unreadable, or has no usable symbol table."""


class UnknownSymbolError(ProbeError):
    """The requested symbol is not in the loaded ELF symbol table."""


class MockFixtureError(ProbeError):
    """The mock backend was given an ELF that is not the bundled demo fixture."""


class BackendUnavailableError(ProbeError):
    """The hardware backend cannot be imported or cannot reach a probe."""


class BackendReadError(ProbeError):
    """The backend failed to read the requested memory range."""


class InvalidArgumentError(ProbeError, ValueError):
    """A tool argument is outside the documented bounds."""
