#!/usr/bin/env python3
"""
Browser Agent Redaction Test - Interactive Test

This script tests the BrowserAgentRedactor with a real browser:
1. Opens a browser (visible, headless=False)
2. Navigates to a test page with form fields
3. User fills in form data manually
3. User presses Enter to confirm
4. Takes screenshot + extracts DOM tree
5. Redacts using DOM tree (hybrid path for embedded content)
6. Saves redacted image + manifest with detailed logs

Usage:
    uv run python manual_test/test_browser_agent.py

Requirements:
    uv sync --extra playwright --extra ocr
    playwright install chromium
"""

import asyncio
import json
import tempfile
from pathlib import Path
from playwright.async_api import async_playwright
from blinker_redact import BrowserAgentRedactor
from blinker_redact.config import load_profile
from blinker_redact.engine import RedactionEngine
from blinker_redact.types import DOMTree, DOMElement, Box


async def test_browser_agent():
    """
    Interactive test: navigate to page, user fills form, then redact with DOM tree.
    """
    print("=" * 70)
    print("BROWSER AGENT REDACTION TEST")
    print("=" * 70)

    # Test URL with form fields
    url = "https://httpbin.org/forms/post"

    async with async_playwright() as p:
        # Launch browser (headless=False so you can see it)
        browser = await p.chromium.launch(headless=False)
        page = await browser.new_page()
        
        # Navigate to test page with form fields
        url = "https://httpbin.org/forms/post"
        print(f"\n[NAVIGATING] Navigating to test form...")
        print(f"   URL: {url}")
        
        await page.goto(url, wait_until="networkidle")
        await page.wait_for_load_state("networkidle")
        await page.wait_for_timeout(2000)

        print("\n" + "=" * 70)
        print("PLEASE FILL IN THE FORM NOW")
        print("=" * 70)
        print("Fill in the following fields:")
        print("  - First Name / Last Name")
        print("  - Email address")
        print("  - Phone number")
        print("  - Address / City / Country")
        print("  - Resume/CV upload")
        print("  - Any other personal information")
        print("\n[WARNING] DO NOT SUBMIT THE FORM")
        print("=" * 70)

        # Wait for user to finish filling (with timeout fallback for CI)
        print("\n[READY] Press ENTER when you have finished filling the form... ")
        try:
            import sys
            import select
            if sys.stdin.isatty():
                ready, _, _ = select.select([sys.stdin], [], [], 120)  # 2 min timeout
                if ready:
                    input()
                else:
                    print("\n[WARN] Timeout waiting for input, proceeding anyway...")
            else:
                print("\n[WARN] Non-interactive environment detected, proceeding without wait...")
        except Exception as e:
            print(f"\n[WARN] Could not wait for input: {e}, proceeding anyway...")

        # Small delay to ensure any async form validation completes
        await page.wait_for_timeout(1000)

        # Initialize redactor
        print("\n[INIT] Initializing BrowserAgentRedactor...")
        redactor = BrowserAgentRedactor(_profile_name="browser-agent")

        # Extract DOM tree
        print("\n[EXTRACT] Extracting DOM tree...")
        dom_tree = await redactor._extract_dom_tree(page)

        print(f"   Text nodes: {len(dom_tree.text_nodes)}")
        print(f"   Form elements: {len(dom_tree.form_elements)}")
        print(f"   Image elements: {len(dom_tree.image_elements)}")
        print(f"   Canvas elements: {len(dom_tree.canvas_elements)}")
        print(f"   Iframe elements: {len(dom_tree.iframe_elements)}")
        print(f"   Video elements: {len(dom_tree.video_elements)}")

        # Check if hybrid path needed
        has_embedded = redactor.engine._page_contains_embedded_content(dom_tree)
        print(f"\n[STATS] Content analysis:")
        print(f"   Embedded content detected: {has_embedded}")
        print(f"   Path: {'Hybrid (DOM + OCR)' if has_embedded else 'DOM-only (fast)'}")

        # Take screenshot
        print("\n[SCREENSHOT] Taking full-page screenshot...")
        screenshot_bytes = await page.screenshot(full_page=True, type="png")

        # Save original screenshot for reference
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            original_path = Path(tmp.name)
            original_path.write_bytes(screenshot_bytes)
        print(f"   Original screenshot saved to: {original_path}")

        # Perform redaction
        print("\n[REDACT] Performing redaction...")
        profile = load_profile("browser-agent")
        engine = RedactionEngine(load_profile("browser-agent"))

        # Take fresh screenshot for redaction
        screenshot_bytes = await page.screenshot(full_page=True, type="png")

        if redactor.engine._page_contains_embedded_content(dom_tree):
            print("   Using HYBRID path (DOM + OCR on embedded content)")
            result = RedactionEngine(load_profile("browser-agent")).hybrid_redact(
                await page.screenshot(full_page=True, type="png"),
                dom_tree,
                capture_text=True
            )
        else:
            print("   Using DOM-only path (fast)")
            result = RedactionEngine(load_profile("browser-agent")).dom_redact(
                await page.screenshot(full_page=True, type="png"),
                dom_tree,
                capture_text=True
            )

        # Save results
        output_dir = Path("test_output")
        output_dir.mkdir(exist_ok=True)

        # Save redacted image using engine.redact
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            source_path = Path(tmp) / "source.png"
            output_path = Path(tmp) / "redacted.png"

            # Save screenshot to temp file
            screenshot_bytes = await page.screenshot(full_page=True, type="png")
            source_path.write_bytes(screenshot_bytes)

            # Use engine directly for file-based redaction
            if has_embedded:
                profile = load_profile("browser-agent")
                engine = RedactionEngine(load_profile("browser-agent"))
                result = engine.redact(
                    source_path,
                    output_dir / "redacted.png",
                    capture_text=True,
                    verify=True
                )
            else:
                profile = load_profile("browser-agent")
                engine = RedactionEngine(load_profile("browser-agent"))
                result = engine.redact(
                    source_path,
                    output_dir / "redacted.png",
                    capture_text=True,
                    verify=True
                )

        # Copy to output directory
        final_output = Path("alten_presubmit_redacted.png")
        (output_dir / "redacted.png").replace(final_output)

        # Save manifest
        manifest = {
            "status": result.status.value,
            "verification": {
                "status": result.verification.status,
                "checked_entities": result.verification.checked_entities,
                "leaks": result.verification.leaks
            },
            "detections": [
                {
                    "entity": d.entity,
                    "source": d.source,
                    "confidence": d.confidence,
                    "box": d.box.model_dump(),
                    "text": d.text
                } for d in result.detections
            ],
            "verification_details": {
                "status": result.verification.status,
                "checked_entities": result.verification.checked_entities,
                "leaks": result.verification.leaks
            },
            "timings_ms": result.timings_ms,
            "warnings": result.warnings
        }

        manifest_path = Path("alten_presubmit_manifest.json")
        with open(manifest_path, "w") as f:
            json.dump(manifest, f, indent=2)

        # Print summary
        print("\n" + "=" * 70)
        print("REDACTION RESULTS")
        print("=" * 70)
        print(f"Status: {result.status.value}")
        print(f"Verification: {result.verification.status}")
        print(f"Leaks: {len(result.verification.leaks)}")
        print()
        print(f"Entities found: {len(result.detections)}")
        for d in sorted(result.detections, key=lambda x: x.box.y):
            print(f"  {d.entity}: conf={d.confidence:.3f} source={d.source} text={d.text}")

        if result.verification.leaks:
            print(f"\n[WARNING] LEAKS DETECTED ({len(result.verification.leaks)}):")
            for leak in result.verification.leaks:
                print(f"  - {leak['entity']}: {leak.get('text', '[redacted]')}")
        else:
            print("\n[OK] No leaks detected")

        print(f"\n[FILES] Output files:")
        print(f"   Redacted image: alten_presubmit_redacted.png")
        print(f"   Manifest: alten_presubmit_manifest.json")
        print(f"   Original screenshot: {original_path}")

        print("\n[DONE] Full manifest saved to: alten_presubmit_manifest.json")

        # Cleanup
        await browser.close()

        print("\n" + "=" * 70)
        print("TEST COMPLETE")
        print("=" * 70)

        return result


if __name__ == "__main__":
    asyncio.run(test_browser_agent())