"""Feature 011: CLI entry point for the Dofus client.

Runs the config-driven farming loop (``TestRunner`` in
:mod:`bot_dofus_3.application.smoke` is the separate smoke-test tool). All
wiring lives in :mod:`bot_dofus_3.bootstrap`; this module only keeps the
documented command. Run it with::

    uv run python -m bot_dofus_3.cli
"""

from __future__ import annotations

from bot_dofus_3 import bootstrap

__all__ = ["main"]


def main(config_path: str = "examples/farm_example.json") -> None:
    """Focus Dofus, print instructions, then run the farming loop."""
    bootstrap.run_farm_loop(config_path)


if __name__ == "__main__":
    main()
