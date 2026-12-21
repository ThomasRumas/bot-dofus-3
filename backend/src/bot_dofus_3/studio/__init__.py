"""GFX Mapping Administration Studio: a web tool for human-assisted gfx -> resource mapping.

The studio reuses the resolution pipeline (:mod:`bot_dofus_3.infrastructure.gfx_resolution`)
and adds a manual-validation layer on top of it: administrator decisions are stored in
``gfx_manual_associations`` / ``gfx_mapping_history`` and re-applied on every resolve, so
the global mapping incorporates them without a duplicate mapping system.

The implementation lives in the layered packages (``presentation``, ``application``,
``domain``, ``infrastructure``), wired in :mod:`bot_dofus_3.bootstrap`; this package
only keeps the documented ``python -m bot_dofus_3.studio`` command.
"""
