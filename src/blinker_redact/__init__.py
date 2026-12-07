"""Blinker — local-first PII redaction."""

from __future__ import annotations

__version__ = "0.1.0"

__all__ = ["__version__"]

# Optional: Playwright integration (requires `uv sync --extra playwright`)
try:
    from .playwright import (
        BrowserAgentRedactor,
        create_dom_tree_from_html,
        create_dom_tree_from_screenshot,
    )
    __all__ += ["BrowserAgentRedactor", "create_dom_tree_from_html", "create_dom_tree_from_screenshot"]
except ImportError:
    pass
