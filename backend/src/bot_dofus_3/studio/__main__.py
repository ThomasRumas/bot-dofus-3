"""Entry point: ``uv run python -m bot_dofus_3.studio`` serves the studio on localhost."""

from __future__ import annotations

from bot_dofus_3.bootstrap import serve_studio

if __name__ == "__main__":
    serve_studio()
