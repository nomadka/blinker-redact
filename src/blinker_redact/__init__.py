"""Blinker — local-first PII redaction."""

from __future__ import annotations

__version__ = "0.1.0"

__all__ = ["__version__"]

# Core engine (always available)
from .engine import RedactionEngine

__all__ += ["RedactionEngine"]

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

# Optional: MCP Server (requires `uv sync --extra mcp`)
try:
    from .mcp_server import BlinkerMCPServer, BrowserAgentConfig
    __all__ += ["BlinkerMCPServer", "BrowserAgentConfig"]
except ImportError:
    pass
