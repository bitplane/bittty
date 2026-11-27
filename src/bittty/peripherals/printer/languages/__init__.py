"""Printer languages: one decoder per language, driving a shared mechanism.

A new printer language is a new parser module registered with the engine, not
another branch inside one. See docs/peripherals.md.
"""

from __future__ import annotations

from .control import LanguageControl
from .crm import CrmDecoder
from .dec_ppl import DecPplParser
from .engine import _PrinterLanguageEngine
from .ppds import PpdsParser

__all__ = [
    "CrmDecoder",
    "DecPplParser",
    "LanguageControl",
    "PpdsParser",
    # Private to the peripheral, but shared across its modules.
    "_PrinterLanguageEngine",
]
