#!/usr/bin/env python3
"""
MCP Server for Blinker Redaction - Browser Agent Integration

Exposes redaction tools for AI agents via Model Context Protocol.
Designed to be used as a configurable sub-agent by a super agent.
"""

import asyncio
import base64
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from blinker_redact import BrowserAgentRedactor
from blinker_redact.config import list_profiles, load_profile, save_profile
from blinker_redact.engine import RedactionEngine
from blinker_redact.types import Box, DOMElement, DOMTree


@dataclass
class BrowserAgentConfig:
    """Configuration for browser agent redaction - highly configurable for super agent."""
    profile: str = "browser-agent"
    headless: bool = True
    wait_for_network_idle: bool = True
    wait_timeout_ms: int = 5000
    viewport_width: int = 1920
    viewport_height: int = 1080
    device_scale_factor: float = 1.0
    user_agent: str | None = None
    extra_headers: dict[str, str] | None = None
    cookies: list[dict] | None = None
    local_storage: dict[str, str] | None = None
    # Redaction options
    capture_text: bool = False
    verification_mode: str = "full"  # "full", "regions", "none"
    blur_sigma: float | None = None
    fill_color: str | None = None
    # Output options
    return_base64: bool = False
    return_manifest: bool = True
    return_dom_tree: bool = False
    save_to_path: str | None = None


# MCP Server class - only defined when MCP is available
try:
    from mcp.server import Server, ServerRequestContext
    from mcp.server.stdio import stdio_server
    from mcp.types import (
        CallToolRequestParams,
        CallToolResult,
        ListToolsResult,
        PaginatedRequestParams,
        TextContent,
        Tool,
    )
    MCP_AVAILABLE = True


    class BlinkerMCPServer:
        """MCP Server exposing Blinker redaction tools for browser agents."""

        def __init__(self, name: str = "blinker-redact"):
            # Build tool list
            self._tools = self._build_tools()

            # Create server with callbacks
            self.server = Server(
                name,
                version="0.1.0",
                title="Blinker Redaction Server",
                description="Local-first PII redaction for browser agents with DOM-assisted extraction",
                on_list_tools=self._list_tools_handler,
                on_call_tool=self._call_tool_handler,
            )

        def _build_tools(self) -> list[Tool]:
            """Define all available tools."""
            return [
                Tool(
                    name="redact_url",
                    description="Navigate to URL, optionally fill form/interact, then redact screenshot with DOM tree",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "url": {"type": "string", "description": "Target URL to navigate to"},
                            "config": {
                                "type": "object",
                                "description": "BrowserAgentConfig overrides",
                                "properties": {
                                    "profile": {"type": "string", "default": "browser-agent"},
                                    "headless": {"type": "boolean", "default": True},
                                    "viewport_width": {"type": "integer", "default": 1920},
                                    "viewport_height": {"type": "integer", "default": 1080},
                                    "capture_text": {"type": "boolean", "default": False},
                                    "return_base64": {"type": "boolean", "default": False},
                                    "return_manifest": {"type": "boolean", "default": True},
                                    "return_dom_tree": {"type": "boolean", "default": False},
                                    "save_to_path": {"type": "string"},
                                }
                            },
                            "form_data": {
                                "type": "object",
                                "description": "Dict of selector -> value to fill before screenshot",
                                "additionalProperties": {"type": "string"}
                            },
                            "wait_for_selector": {"type": "string"},
                            "wait_for_navigation": {"type": "boolean", "default": True},
                            "click_selector": {"type": "string"},
                            "scroll_to_bottom": {"type": "boolean", "default": False},
                            "evaluate_js": {"type": "string"},
                        },
                        "required": ["url"]
                    }
                ),
                Tool(
                    name="redact_image",
                    description="Redact an image (base64 encoded) with optional DOM tree",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "image_base64": {"type": "string", "description": "Base64 encoded PNG/JPEG image"},
                            "dom_tree": {"type": "object", "description": "Optional DOMTree dict"},
                            "config": {
                                "type": "object",
                                "properties": {
                                    "profile": {"type": "string", "default": "browser-agent"},
                                    "capture_text": {"type": "boolean", "default": False},
                                    "return_base64": {"type": "boolean", "default": False},
                                    "return_manifest": {"type": "boolean", "default": True},
                                    "save_to_path": {"type": "string"},
                                }
                            },
                        },
                        "required": ["image_base64"]
                    }
                ),
                Tool(
                    name="extract_dom_tree",
                    description="Extract DOM tree from a URL without redacting",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "url": {"type": "string", "description": "Target URL"},
                            "config": {
                                "type": "object",
                                "properties": {
                                    "profile": {"type": "string", "default": "browser-agent"},
                                    "headless": {"type": "boolean", "default": True},
                                    "viewport_width": {"type": "integer", "default": 1920},
                                    "viewport_height": {"type": "integer", "default": 1080},
                                }
                            },
                            "form_data": {
                                "type": "object",
                                "additionalProperties": {"type": "string"}
                            },
                            "wait_for_selector": {"type": "string"},
                            "click_selector": {"type": "string"},
                            "evaluate_js": {"type": "string"},
                        },
                        "required": ["url"]
                    }
                ),
                Tool(
                    name="preview_detections",
                    description="Preview what would be detected/redacted without actually redacting",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "url": {"type": "string", "description": "Target URL"},
                            "config": {
                                "type": "object",
                                "properties": {
                                    "profile": {"type": "string", "default": "browser-agent"},
                                    "headless": {"type": "boolean", "default": True},
                                }
                            },
                        },
                        "required": ["url"]
                    }
                ),
                Tool(
                    name="list_profiles",
                    description="List all available redaction profiles",
                    inputSchema={"type": "object", "properties": {}}
                ),
                Tool(
                    name="get_profile",
                    description="Get a specific profile configuration",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "profile_name": {"type": "string"}
                        },
                        "required": ["profile_name"]
                    }
                ),
                Tool(
                    name="save_profile",
                    description="Save a custom profile",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "name": {"type": "string"},
                            "config": {"type": "object"},
                            "extends": {"type": "string"},
                        },
                        "required": ["name", "config"]
                    }
                ),
                Tool(
                    name="verify_redaction",
                    description="Verify a redacted image has no leaks",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "original_base64": {"type": "string", "description": "Original image base64"},
                            "redacted_base64": {"type": "string", "description": "Redacted image base64"},
                            "dom_tree": {"type": "object", "description": "Optional DOM tree for hybrid verification"},
                        },
                        "required": ["original_base64", "redacted_base64"]
                    }
                ),
                Tool(
                    name="usage_report",
                    description="Get usage/token report",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "days": {"type": "integer", "default": 7},
                            "entity": {"type": "string"},
                        }
                    }
                ),
                Tool(
                    name="redact_batch",
                    description="Batch redact all matching files in a directory with filtering options",
                    inputSchema={
                        "type": "object",
                        "properties": {
                            "input_dir": {"type": "string", "description": "Source directory path"},
                            "output_dir": {"type": "string", "description": "Destination directory path"},
                            "profile": {"type": "string", "default": "screenshot-default", "description": "Redaction profile to use"},
                            "filters": {
                                "type": "object",
                                "description": "File filtering configuration",
                                "properties": {
                                    "include_patterns": {"type": "array", "items": {"type": "string"}, "description": "Glob patterns to include"},
                                    "exclude_patterns": {"type": "array", "items": {"type": "string"}, "description": "Glob patterns to exclude"},
                                    "include_regex": {"type": "string", "description": "Regex pattern to include"},
                                    "exclude_regex": {"type": "string", "description": "Regex pattern to exclude"},
                                    "extensions": {"type": "array", "items": {"type": "string"}, "description": "File extensions to include (e.g. [\".png\", \".jpg\", \".pdf\"])"},
                                    "modified_after": {"type": "string", "format": "date-time", "description": "ISO datetime - only files modified after this"},
                                    "modified_before": {"type": "string", "format": "date-time", "description": "ISO datetime - only files modified before this"},
                                    "recursive": {"type": "boolean", "default": False, "description": "Process subdirectories recursively"},
                                    "max_depth": {"type": "integer", "description": "Max recursion depth (requires recursive=true)"},
                                    "max_files": {"type": "integer", "description": "Maximum number of files to process"},
                                    "skip_existing": {"type": "boolean", "default": True, "description": "Skip files where output already exists"},
                                }
                            },
                        },
                        "required": ["input_dir", "output_dir"]
                    }
                ),
            ]

        async def _list_tools_handler(
            self,
            context: ServerRequestContext,
            params: PaginatedRequestParams | None = None,
        ) -> ListToolsResult:
            return ListToolsResult(tools=self._tools)

        async def _call_tool_handler(
            self,
            context: ServerRequestContext,
            params: CallToolRequestParams,
        ) -> CallToolResult:
            name = params.name
            arguments = params.arguments or {}

            try:
                if name == "redact_url":
                    result = await self._redact_url(**arguments)
                elif name == "redact_image":
                    result = await self._redact_image(**arguments)
                elif name == "extract_dom_tree":
                    result = await self._extract_dom_tree(**arguments)
                elif name == "preview_detections":
                    result = await self._preview_detections(**arguments)
                elif name == "list_profiles":
                    result = await self._list_profiles()
                elif name == "get_profile":
                    result = await self._get_profile(**arguments)
                elif name == "save_profile":
                    result = await self._save_profile(**arguments)
                elif name == "verify_redaction":
                    result = await self._verify_redaction(**arguments)
                elif name == "usage_report":
                    result = await self._usage_report(**arguments)
                elif name == "redact_batch":
                    result = await self._redact_batch(**arguments)
                else:
                    raise ValueError(f"Unknown tool: {name}")

                return CallToolResult(content=[TextContent(type="text", text=json.dumps(result, indent=2))])
            except Exception as e:
                return CallToolResult(
                    content=[TextContent(type="text", text=json.dumps({"error": str(e), "success": False}))],
                    isError=True
                )

        # Tool implementations
        async def _redact_url(
            self,
            url: str,
            config: dict[str, Any] | None = None,
            form_data: dict[str, str] | None = None,
            wait_for_selector: str | None = None,
            wait_for_navigation: bool = True,
            click_selector: str | None = None,
            scroll_to_bottom: bool = False,
            evaluate_js: str | None = None,
        ) -> dict[str, Any]:
            from playwright.async_api import async_playwright

            cfg = BrowserAgentConfig(**(config or {}))

            async with async_playwright() as p:
                browser = await p.chromium.launch(
                    headless=cfg.headless,
                    args=[f"--window-size={cfg.viewport_width},{cfg.viewport_height}"]
                )
                context = await browser.new_context(
                    viewport={"width": cfg.viewport_width, "height": cfg.viewport_height},
                    device_scale_factor=cfg.device_scale_factor,
                    user_agent=cfg.user_agent,
                    extra_http_headers=cfg.extra_headers,
                )

                if cfg.cookies:
                    await context.add_cookies(cfg.cookies)

                page = await context.new_page()

                if cfg.local_storage:
                    await page.evaluate(
                        f"""() => {{ Object.assign(localStorage, {json.dumps(cfg.local_storage)}); }}"""
                    )

                await page.goto(url, wait_until="networkidle" if cfg.wait_for_network_idle else "load")
                await page.wait_for_load_state("networkidle")

                if wait_for_selector:
                    await page.wait_for_selector(wait_for_selector, timeout=cfg.wait_timeout_ms)

                if form_data:
                    for selector, value in form_data.items():
                        await page.fill(selector, value)

                if click_selector:
                    await page.click(click_selector)
                    if wait_for_navigation:
                        await page.wait_for_load_state("networkidle")

                if scroll_to_bottom:
                    await page.evaluate("() => window.scrollTo(0, document.body.scrollHeight)")
                    await page.wait_for_timeout(1000)

                if evaluate_js:
                    await page.evaluate(evaluate_js)

                # Take screenshot and extract DOM
                screenshot_bytes = await page.screenshot(full_page=True, type="png")
                redactor = BrowserAgentRedactor(_profile_name=cfg.profile)
                dom_tree = await redactor._extract_dom_tree(page)

                # Redact
                profile = load_profile(cfg.profile)
                engine = RedactionEngine(profile)

                has_embedded = engine._page_contains_embedded_content(dom_tree)

                if has_embedded:
                    result = engine.hybrid_redact(
                        screenshot_bytes, dom_tree, capture_text=cfg.capture_text
                    )
                else:
                    result = engine.dom_redact(
                        screenshot_bytes, dom_tree, capture_text=cfg.capture_text
                    )

                # Prepare response
                response = {
                    "success": True,
                    "url": url,
                    "profile": cfg.profile,
                    "verification_mode": cfg.verification_mode,
                    "entities_found": len(result.detections) if result.detections else 0,
                    "entities": [
                        {
                            "type": d.type,
                            "text": d.text if cfg.capture_text else "[REDACTED]",
                            "bbox": {"x": d.box.x, "y": d.box.y, "w": d.box.w, "h": d.box.h},
                            "confidence": d.confidence,
                        }
                        for d in (result.detections or [])
                    ],
                }

                if cfg.return_base64:
                    response["redacted_image_base64"] = base64.b64encode(result.redacted_image).decode()

                if cfg.return_manifest:
                    response["manifest"] = result.manifest

                if cfg.return_dom_tree:
                    response["dom_tree"] = self._dom_tree_to_dict(dom_tree)

                if cfg.save_to_path:
                    Path(cfg.save_to_path).write_bytes(result.redacted_image)
                    response["saved_to"] = cfg.save_to_path

                await browser.close()
                return response

        async def _redact_image(
            self,
            image_base64: str,
            dom_tree: dict[str, Any] | None = None,
            config: dict[str, Any] | None = None,
        ) -> dict[str, Any]:
            image_bytes = base64.b64decode(image_base64)
            cfg = BrowserAgentConfig(**(config or {}))
            profile = load_profile(cfg.profile)
            engine = RedactionEngine(profile)

            dom = None
            if dom_tree:
                dom = self._dict_to_dom_tree(dom_tree)

            has_embedded = engine._page_contains_embedded_content(dom) if dom else False

            if has_embedded and dom:
                result = engine.hybrid_redact(image_bytes, dom, capture_text=cfg.capture_text)
            elif dom:
                result = engine.dom_redact(image_bytes, dom, capture_text=cfg.capture_text)
            else:
                result = engine.redact(image_bytes, capture_text=cfg.capture_text)

            response = {
                "success": True,
                "entities_found": len(result.detections) if result.detections else 0,
                "entities": [
                    {
                        "type": d.type,
                        "text": d.text if cfg.capture_text else "[REDACTED]",
                        "bbox": {"x": d.box.x, "y": d.box.y, "w": d.box.w, "h": d.box.h},
                        "confidence": d.confidence,
                    }
                    for d in (result.detections or [])
                ],
            }

            if cfg.return_base64:
                response["redacted_image_base64"] = base64.b64encode(result.redacted_image).decode()

            if cfg.return_manifest:
                response["manifest"] = result.manifest

            if cfg.save_to_path:
                Path(cfg.save_to_path).write_bytes(result.redacted_image)
                response["saved_to"] = cfg.save_to_path

            return response

        async def _extract_dom_tree(
            self,
            url: str,
            config: dict[str, Any] | None = None,
            form_data: dict[str, str] | None = None,
            wait_for_selector: str | None = None,
            click_selector: str | None = None,
            evaluate_js: str | None = None,
        ) -> dict[str, Any]:
            from playwright.async_api import async_playwright

            cfg = BrowserAgentConfig(**(config or {}))

            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=cfg.headless)
                context = await browser.new_context(
                    viewport={"width": cfg.viewport_width, "height": cfg.viewport_height},
                    device_scale_factor=cfg.device_scale_factor,
                )
                page = await context.new_page()

                await page.goto(url, wait_until="networkidle" if cfg.wait_for_network_idle else "load")

                if wait_for_selector:
                    await page.wait_for_selector(wait_for_selector, timeout=cfg.wait_timeout_ms)

                if form_data:
                    for selector, value in form_data.items():
                        await page.fill(selector, value)

                if click_selector:
                    await page.click(click_selector)
                    await page.wait_for_load_state("networkidle")

                if evaluate_js:
                    await page.evaluate(evaluate_js)

                redactor = BrowserAgentRedactor(_profile_name=cfg.profile)
                dom_tree = await redactor._extract_dom_tree(page)

                await browser.close()

                return {
                    "success": True,
                    "url": url,
                    "dom_tree": self._dom_tree_to_dict(dom_tree),
                }

        async def _preview_detections(
            self,
            url: str,
            config: dict[str, Any] | None = None,
        ) -> dict[str, Any]:
            result = await self._redact_url(url, config, None, None, True, None, False, None)
            result["preview_only"] = True
            return result

        async def _list_profiles(self) -> dict[str, Any]:
            profiles = list_profiles()
            return {"profiles": profiles}

        async def _get_profile(self, profile_name: str) -> dict[str, Any]:
            profile = load_profile(profile_name)
            return {
                "name": profile.name,
                "entities": profile.entities,
                "redaction": profile.redaction,
                "verification": profile.verification,
                "ocr": profile.ocr,
            }

        async def _save_profile(
            self,
            name: str,
            config: dict[str, Any],
            extends: str | None = None,
        ) -> dict[str, Any]:
            save_profile(name, config, extends=extends)
            return {"success": True, "name": name, "extends": extends}

        async def _verify_redaction(
            self,
            original_base64: str,
            redacted_base64: str,
            dom_tree: dict[str, Any] | None = None,
        ) -> dict[str, Any]:
            original = base64.b64decode(original_base64)
            redacted = base64.b64decode(redacted_base64)

            profile = load_profile("browser-agent")
            engine = RedactionEngine(profile)

            dom = None
            if dom_tree:
                dom = self._dict_to_dom_tree(dom_tree)

            result = engine.verify(original, redacted, dom)

            return {
                "leak_detected": result.leak_detected,
                "leaks": result.leaks,
                "verified_entities": len(result.verified_entities) if result.verified_entities else 0,
            }

        async def _usage_report(
            self,
            days: int = 7,
            entity: str | None = None,
        ) -> dict[str, Any]:
            from blinker_redact.engine import UsageLedger
            ledger = UsageLedger()
            report = ledger.get_report(days=days, entity=entity)
            return report

        async def _redact_batch(
            self,
            input_dir: str,
            output_dir: str,
            profile: str = "screenshot-default",
            filters: dict[str, Any] | None = None,
        ) -> dict[str, Any]:
            from datetime import datetime
            from pathlib import Path

            from blinker_redact.batch import BatchFilterConfig, redact_batch

            f = filters or {}

            # Parse filter config
            filter_config = BatchFilterConfig(
                include_patterns=f.get("include_patterns", []),
                exclude_patterns=f.get("exclude_patterns", []),
                include_regex=f.get("include_regex"),
                exclude_regex=f.get("exclude_regex"),
                extensions=f.get("extensions", []),
                modified_after=datetime.fromisoformat(f["modified_after"]) if f.get("modified_after") else None,
                modified_before=datetime.fromisoformat(f["modified_before"]) if f.get("modified_before") else None,
                recursive=f.get("recursive", False),
                max_depth=f.get("max_depth"),
                max_files=f.get("max_files"),
                skip_existing=f.get("skip_existing", True),
            )

            result = await redact_batch(
                Path(input_dir),
                Path(output_dir),
                profile_name=profile,
                filter_config=filter_config,
            )

            return result.to_dict()

        def _dom_tree_to_dict(self, dom_tree: DOMTree) -> dict[str, Any]:
            def elem_to_dict(e: DOMElement) -> dict:
                return {
                    "text": e.text,
                    "box": {"x": e.box.x, "y": e.box.y, "w": e.box.w, "h": e.box.h},
                    "tag": e.tag,
                    "attributes": e.attributes,
                    "element_type": e.element_type,
                }

            return {
                "text_nodes": [elem_to_dict(e) for e in dom_tree.text_nodes],
                "form_elements": [elem_to_dict(e) for e in dom_tree.form_elements],
                "image_elements": [elem_to_dict(e) for e in dom_tree.image_elements],
                "video_elements": [elem_to_dict(e) for e in dom_tree.video_elements],
                "canvas_elements": [elem_to_dict(e) for e in dom_tree.canvas_elements],
                "iframe_elements": [elem_to_dict(e) for e in dom_tree.iframe_elements],
                "viewport_width": dom_tree.viewport_width,
                "viewport_height": dom_tree.viewport_height,
                "device_pixel_ratio": dom_tree.device_pixel_ratio,
            }

        def _dict_to_dom_tree(self, data: dict[str, Any]) -> DOMTree:
            def dict_to_elem(d: dict) -> DOMElement:
                return DOMElement(
                    text=d.get("text", ""),
                    box=Box(
                        x=d["box"]["x"],
                        y=d["box"]["y"],
                        w=d["box"]["w"],
                        h=d["box"]["h"],
                    ),
                    tag=d.get("tag", "div"),
                    attributes=d.get("attributes", {}),
                    element_type=d.get("element_type"),
                )

            return DOMTree(
                text_nodes=[dict_to_elem(e) for e in data.get("text_nodes", [])],
                form_elements=[dict_to_elem(e) for e in data.get("form_elements", [])],
                image_elements=[dict_to_elem(e) for e in data.get("image_elements", [])],
                video_elements=[dict_to_elem(e) for e in data.get("video_elements", [])],
                canvas_elements=[dict_to_elem(e) for e in data.get("canvas_elements", [])],
                iframe_elements=[dict_to_elem(e) for e in data.get("iframe_elements", [])],
                viewport_width=data.get("viewport_width", 0),
                viewport_height=data.get("viewport_height", 0),
                device_pixel_ratio=data.get("device_pixel_ratio", 1.0),
            )

        async def run(self):
            """Run the MCP server over stdio."""
            async with stdio_server() as (read_stream, write_stream):
                await self.server.run(read_stream, write_stream, self.server.create_initialization_options())


except ImportError:
    MCP_AVAILABLE = False

    class BlinkerMCPServer:
        """Placeholder when MCP is not available."""

        def __init__(self, name: str = "blinker-redact"):
            raise RuntimeError("MCP not available. Install with: pip install mcp")


def main():
    """Entry point for MCP server."""
    server = BlinkerMCPServer()
    asyncio.run(server.run())


if __name__ == "__main__":
    main()