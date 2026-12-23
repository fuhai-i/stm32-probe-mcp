"""``python -m stm32_probe_mcp`` entry point."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
