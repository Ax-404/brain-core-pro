#!/usr/bin/env python3
"""Contrôle anti-slop de l'écriture, branché dans le flux déjà présent."""

from __future__ import annotations

from brain_core.anti_slop import main_writing


if __name__ == "__main__":
    raise SystemExit(main_writing())
