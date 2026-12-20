#!/usr/bin/env python3
"""RESERVED for Phase B2 (`game_humanoid` modular assembler, PRO_01_HUMANOID_MPFB2_SPEC).

Not implemented in B1 by design: the modular humanoid pipeline (MPFB2 base mesh,
Surface Deform wardrobe, Data Transfer bones, RGB Color-ID masks) belongs to B2 and
must never be mixed with the `game_creature` pipeline.
"""

from __future__ import annotations

import sys

MESSAGE = (
    "game_humanoid headless assembler is reserved for Phase B2 "
    "(PRO_01_HUMANOID_MPFB2_SPEC); it is not implemented in B1."
)


def main() -> int:
    print(MESSAGE, file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
