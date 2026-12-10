"""Playwright integration for browser agent redaction (optional extra).

This module provides a convenient wrapper for browser agents that uses Playwright
to extract DOM trees and screenshots. It's completely optional - the core
redaction engine works without Playwright.

Install with: uv sync --extra playwright
Then run: playwright install chromium
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from blinker_redact.config import load_profile
from blinker_redact.engine import RedactionEngine
from blinker_redact.types import Box, DOMElement, DOMTree, TaskResult

if TYPE_CHECKING:
    from playwright.async_api import Page

# JavaScript to extract DOM tree from a page
EXTRACT_DOM_TREE_JS = r"""
() => {
    const viewportWidth = window.innerWidth;
    const viewportHeight = window.innerHeight;

    function clampRect(rect) {
        if (rect.width <= 0 || rect.height <= 0) return null;
        const x = Math.max(0, Math.min(rect.x, viewportWidth));
        const y = Math.max(0, Math.min(rect.y, viewportHeight));
        const w = Math.min(rect.width, viewportWidth - x);
        const h = Math.min(rect.height, viewportHeight - y);
        if (w <= 0 || h <= 0) return null;
        return {x: x / viewportWidth, y: y / viewportHeight, w: w / viewportWidth, h: h / viewportHeight};
    }

    function getAttributes(el) {
        const attrs = {};
        for (const attr of el.attributes) {
            attrs[attr.name] = attr.value;
        }
        return attrs;
    }

    function getFormValue(el) {
        if (el.tagName.toLowerCase() === 'select') {
            const selected = el.options[el.selectedIndex];
            return selected ? selected.text : '';
        }
        return el.value || '';
    }

    function processTextNodes(root) {
        const nodes = [];
        const walker = document.createTreeWalker(
            root,
            NodeFilter.SHOW_TEXT,
            null,
            false
        );
        let node;
        while (node = walker.nextNode()) {
            const parent = node.parentElement;
            if (!parent) continue;
            
            const rect = parent.getBoundingClientRect();
            const bbox = clampRect(rect);
            if (!bbox) continue;
            
            const text = node.textContent.trim();
            if (!text) continue;
            
            const attrs = {};
            for (const attr of parent.attributes) {
                attrs[attr.name] = attr.value;
            }
            
            nodes.push({
                text: node.textContent.trim(),
                bbox: bbox,
                tag: parent.tagName.toLowerCase(),
                attributes: attrs
            });
        }
        return nodes;
    }

    function processFormElements(root) {
        const formElements = [];
        const formSelectors = 'input, textarea, select';
        for (const el of root.querySelectorAll('input, textarea, select')) {
            const rect = el.getBoundingClientRect();
            const bbox = clampRect(rect);
            if (!bbox) continue;
            
            let value = '';
            if (el.tagName.toLowerCase() === 'select') {
                const selected = el.options[el.selectedIndex];
                value = selected ? selected.text : '';
            } else {
                value = el.value || '';
            }
            
            if (!value.trim()) continue;
            
            const attrs = {};
            for (const attr of el.attributes) {
                attrs[attr.name] = attr.value;
            }
            
            formElements.push({
                text: value,
                bbox: bbox,
                tag: el.tagName.toLowerCase(),
                attributes: attrs,
                inputType: el.type || (el.tagName.toLowerCase() === 'select' ? 'select' : null)
            });
        }
        return formElements;
    }

    function traverseShadowDOM(root) {
        const nodes = [];
        const formElements = [];
        
        // Process light DOM
        nodes.push(...processTextNodes(root));
        formElements.push(...processFormElements(root));
        
        // Recursively process shadow DOMs
        for (const el of root.querySelectorAll('*')) {
            if (el.shadowRoot) {
                const shadowResult = traverseShadowDOM(el.shadowRoot);
                nodes.push(...shadowResult.nodes);
                formElements.push(...shadowResult.formElements);
            }
        }
        
        return {nodes, formElements};
    }

    function collectMediaElements(root) {
        for (const el of root.querySelectorAll('img, video, canvas, iframe')) {
            const rect = el.getBoundingClientRect();
            if (rect.width <= 0 || rect.height <= 0) continue;
            
            const viewportWidth = window.innerWidth;
            const viewportHeight = window.innerHeight;
            const x = Math.max(0, Math.min(rect.x, viewportWidth));
            const y = Math.max(0, Math.min(rect.y, viewportHeight));
            const w = Math.min(rect.width, viewportWidth - x);
            const h = Math.min(rect.height, viewportHeight - y);
            if (w <= 0 || h <= 0) continue;
            
            const attrs = {};
            for (const attr of el.attributes) {
                attrs[attr.name] = attr.value;
            }
            
            mediaElements.push({
                text: '',
                bbox: {
                    x: x / viewportWidth,
                    y: y / viewportHeight,
                    w: w / viewportWidth,
                    h: h / viewportHeight
                },
                tag: el.tagName.toLowerCase(),
                attributes: attrs
            });
        }
        
        // Recurse into shadow DOMs
        for (const el of root.querySelectorAll('*')) {
            if (el.shadowRoot) {
                collectMediaElements(el.shadowRoot);
            }
        }
    }
    
    // Start traversal from document.body
    const {nodes, formElements} = traverseShadowDOM(document.body);

    // Also collect image/video/canvas/iframe elements from all roots
    const mediaElements = [];
    collectMediaElements(document.body);

    return {
        textNodes: nodes,
        formElements: formElements,
        imageElements: mediaElements.filter(e => e.tag === 'img'),
        videoElements: mediaElements.filter(e => e.tag === 'video'),
        canvasElements: mediaElements.filter(e => e.tag === 'canvas'),
        iframeElements: mediaElements.filter(e => e.tag === 'iframe'),
        viewportWidth: window.innerWidth,
        viewportHeight: window.innerHeight,
        devicePixelRatio: window.devicePixelRatio || 1
    };
}
"""


@dataclass
class BrowserAgentRedactor:
    """Convenience wrapper for browser agent redaction with Playwright.
    
    This is a convenience wrapper that uses Playwright to extract DOM trees
    and screenshots. The core redaction engine works without Playwright.
    
    Usage:
        redactor = BrowserAgentRedactor(profile="browser-agent")
        result = await redactor.redact_page(page)  # Auto-extracts DOM
        # Or with pre-extracted DOM:
        result = await redactor.redact_page(page, dom_tree=dom_tree)
    """
    
    _profile_name: str = "browser-agent"
    _engine: RedactionEngine | None = None
    _playwright_available: bool = False
    _Page: type | None = None
    
    def __post_init__(self):
        # Lazy-load Playwright
        try:
            from playwright.async_api import Page
            self._Page = Page
            self._playwright_available = True
        except ImportError:
            self._playwright_available = False
        
        # Initialize engine
        profile = load_profile(self._profile_name)
        self._engine = RedactionEngine(profile)
    
    @property
    def engine(self) -> RedactionEngine:
        return self._engine
    
    @property
    def profile_name(self) -> str:
        return self._profile_name
    
    @profile_name.setter
    def profile_name(self, value: str):
        self._profile_name = value
        profile = load_profile(value)
        self._engine = RedactionEngine(profile)
    
    async def redact_page(
        self,
        page: Page | None = None,
        *,
        dom_tree: DOMTree | None = None,
        extract_dom: bool = True,
        capture_text: bool = False,
        verify: bool | None = None,
    ) -> TaskResult:
        """Redact a browser page.
        
        Args:
            page: Playwright Page object (required if extracting DOM or no dom_tree provided)
            dom_tree: Pre-extracted DOMTree (if provided, skips extraction)
            extract_dom: If dom_tree not provided, auto-extract using Playwright
            capture_text: Include detected text in manifest
            verify: Override verification setting
            
        Returns:
            TaskResult with redacted image bytes and manifest
            
        Raises:
            ValueError: If neither dom_tree nor extract_dom with Playwright available
            RuntimeError: If Playwright not available but required
        """
        # Determine DOM tree source
        if dom_tree is None:
            if not extract_dom:
                raise ValueError(
                    "dom_tree must be provided when extract_dom=False. "
                    "Either provide dom_tree or set extract_dom=True with Playwright installed."
                )
            if not self._playwright_available:
                raise RuntimeError(
                    "Playwright not available. Install with: uv sync --extra playwright && playwright install chromium"
                )
            if page is None:
                raise ValueError("page is required when extract_dom=True")
            dom_tree = await self._extract_dom_tree(page)
        
        # Take screenshot
        if page is None:
            raise ValueError("page is required for screenshot")
        
        screenshot_bytes = await page.screenshot(full_page=True, type="png")
        
        # Classify and redact
        if self._engine._page_contains_embedded_content(dom_tree):
            result = self._engine.hybrid_redact(screenshot_bytes, dom_tree, capture_text=capture_text)
        else:
            result = self._engine.dom_redact(screenshot_bytes, dom_tree, capture_text=capture_text)
        
        return result
    
    async def _extract_dom_tree(self, page: Page) -> DOMTree:
        """Extract DOM tree from Playwright page."""
        from blinker_redact.types import DOMElement, DOMTree
        
        result = await page.evaluate(EXTRACT_DOM_TREE_JS)
        
        def make_element(item: dict) -> DOMElement:
            return DOMElement(
                text=item.get("text", ""),
                box=Box(
                    x=item["bbox"]["x"] / result["viewportWidth"],
                    y=item["bbox"]["y"] / result["viewportHeight"],
                    w=item["bbox"]["w"] / result["viewportWidth"],
                    h=item["bbox"]["h"] / result["viewportHeight"],
                ),
                tag=item.get("tag", "div"),
                attributes=item.get("attributes", {}),
                element_type=item.get("inputType") or item.get("elementType")
            )
        
        return DOMTree(
            text_nodes=[make_element(n) for n in result.get("textNodes", [])],
            form_elements=[make_element(n) for n in result.get("formElements", [])],
            image_elements=[make_element(n) for n in result.get("imageElements", [])],
            video_elements=[make_element(n) for n in result.get("videoElements", [])],
            canvas_elements=[make_element(n) for n in result.get("canvasElements", [])],
            iframe_elements=[make_element(n) for n in result.get("iframeElements", [])],
            viewport_width=result.get("viewportWidth", 0),
            viewport_height=result.get("viewportHeight", 0),
            device_pixel_ratio=result.get("devicePixelRatio", 1.0),
        )


# ---------------------------------------------------------------------------
# Testing helpers (work without Playwright)
# ---------------------------------------------------------------------------

def create_dom_tree_from_html(
    html: str, 
    viewport_width: int = 1920, 
    viewport_height: int = 1080
) -> DOMTree:
    """Create a DOMTree from static HTML for testing without a browser.
    
    Uses BeautifulSoup to parse HTML and extract text nodes and elements.
    """
    from bs4 import BeautifulSoup

    from blinker_redact.types import DOMElement, DOMTree
    
    soup = BeautifulSoup(html, "html.parser")
    
    def extract_elements(soup_obj, tag_names):
        elements = []
        for el in soup_obj.find_all(tag_names):
            if not el.get_text(strip=True):
                continue
            text = el.get_text(strip=True)
            if not text:
                continue
            elements.append({
                "text": text,
                "bbox": {"x": 0, "y": 0, "w": 100, "h": 20},
                "tag": el.name.lower(),
                "attributes": dict(el.attrs)
            })
        return elements
    
    text_nodes = []
    for item in extract_elements(soup, ["p", "span", "div", "h1", "h2", "h3", "h4", "h5", "h6", "a", "li", "td", "th", "input", "textarea", "button", "label"]):
        text_nodes.append(DOMElement(
            text=item["text"],
            box=Box(x=0, y=0, w=0.1, h=0.02),
            tag=item["tag"],
            attributes=item["attributes"]
        ))
    
    # Extract media elements
    media_elements = []
    for item in extract_elements(soup, ["img", "video", "canvas", "iframe"]):
        media_elements.append(DOMElement(
            text="",
            box=Box(x=0, y=0, w=0.1, h=0.1),
            tag=item["tag"],
            attributes=item["attributes"]
        ))
    
    return DOMTree(
        text_nodes=text_nodes,
        image_elements=[e for e in media_elements if e.tag == "img"],
        video_elements=[e for e in media_elements if e.tag == "video"],
        canvas_elements=[e for e in media_elements if e.tag == "canvas"],
        iframe_elements=[e for e in media_elements if e.tag == "iframe"],
        viewport_width=viewport_width,
        viewport_height=viewport_height,
    )


def create_dom_tree_from_screenshot(screenshot_bytes: bytes) -> DOMTree:
    """Fallback: use OCR on screenshot to create a basic DOM tree.
    
    Less accurate than browser-extracted DOM, but works for testing.
    """
    import cv2
    import numpy as np

    from blinker_redact.detectors.ocr import get_text_spans
    from blinker_redact.types import DOMElement, DOMTree
    
    # Load image
    np.frombuffer(screenshot_bytes, np.uint8)
    bgr = cv2.imdecode(screenshot_bytes, cv2.IMREAD_COLOR)
    if bgr is None:
        raise ValueError("Invalid image bytes")
    height, width = bgr.shape[:2]
    
    # Use OCR to get text spans
    spans = get_text_spans(bgr, width, height)
    
    # Convert spans to DOM elements
    text_nodes = []
    for span in spans:
        if span.text.strip():
            text_nodes.append(DOMElement(
                text=span.text,
                box=span.box,
                tag="span",
                attributes={}
            ))
    
    return DOMTree(
        text_nodes=text_nodes,
        image_elements=[],
        video_elements=[],
        canvas_elements=[],
        iframe_elements=[],
        viewport_width=width,
        viewport_height=height,
    )