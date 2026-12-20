"""GFX Mapping Administration Studio: a web tool for human-assisted gfx -> resource mapping.

The studio reuses the existing resolution pipeline (:mod:`bot_dofus_3.services.gfx_resolution`)
and adds a manual-validation layer on top of it: administrator decisions are stored in
``gfx_manual_associations`` / ``gfx_mapping_history`` and re-applied on every resolve, so
the global mapping incorporates them without a duplicate mapping system.
"""

from bot_dofus_3.studio.app import create_app

__all__ = ["create_app"]
