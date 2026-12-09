# Manual Tests

This folder contains scripts for manual testing of the Blinker redaction engine.

## Test Scripts

### `test_browser_agent.py`
Interactive test for the BrowserAgentRedactor with a real browser.

**Prerequisites:**
```bash
# Install dependencies
uv sync --extra playwright --extra ocr
playwright install chromium
```

**Run:**
```bash
uv run python manual_test/test_browser_agent.py
```

**What it does:**
1. Opens a visible Chromium browser
2. Navigates to `https://httpbin.org/forms/post` (a test form page)
3. Waits for you to fill in form fields manually
4. Press Enter when done filling
5. Takes screenshot + extracts DOM tree
6. Redacts using DOM tree (hybrid path if embedded content detected)
7. Saves `redacted.png` + `manifest.json`

### Quick Test (CLI only)

```bash
# Quick test with existing image
uv run bkr redact "manual_test/test_articles/alten-presubmit.png" --profile browser-agent --output test_redacted.png --capture-text

# With custom profile (lower thresholds for name/phone)
cat > my-profile.yaml << 'EOF'
version: 1
name: my-browser-agent
extends: browser-agent
entities:
  person_name:
    enabled: true
    threshold: 0.35
  phone:
    enabled: true
    threshold: 0.4
EOF

uv run bkr redact screenshot.png --profile my-profile.yaml --capture-text
```

## Test Files

| File | Description |
|------|-------------|
| `test_browser_agent.py` | Interactive browser test with Playwright |
| `test_articles/alten-presubmit.png` | Sample image with PII for testing |
| `debug_dom.py` | Debug script to inspect DOM extraction |
| `debug_form_elements.js` | JavaScript for form element extraction |

## Running Tests

```bash
# Install dependencies
uv sync --extra playwright --extra ocr --extra semantic
playwright install chromium

# Run interactive test
uv run python manual_test/test_browser_agent.py

# Quick CLI test
uv run bkr redact manual_test/test_articles/alten-presubmit.png --profile browser-agent --output test_redacted.png --capture-text
```

## Debug Scripts

### `debug_dom.py`
Inspects DOM extraction to see what form elements are found.

```bash
uv run python manual_test/debug_dom.py
```

### `debug_form_elements.js`
JavaScript for extracting form elements from DOM (used by debug script).

## Test Data

### `test_articles/alten-presubmit.png`
Sample SmartRecruiters job application screenshot with PII for testing.
Contains: name, email, phone, address, signature area, embedded document viewer.

## Expected Results

When running the interactive test:
1. Browser opens to test form page
2. You fill in form fields manually
3. Press Enter to trigger redaction
3. Script extracts DOM, takes screenshot, redacts
4. Outputs: `redacted.png` + `manifest.json`
5. Manifest contains: detections, verification status, leaks, timings

## Expected Output Files

| File | Description |
|------|-------------|
| `redacted.png` | Redacted output image |
| `manifest.json` | Detailed JSON with detections, verification, timings |
| `original.png` | Original screenshot (saved in temp) |

## Troubleshooting

| Issue | Solution |
|-------|----------|
| Playwright not found | `uv sync --extra playwright && playwright install chromium` |
| No OCR detections | `uv sync --extra ocr` |
| No GLiNER detections | `uv sync --extra semantic` |
| Playwright not found | `playwright install chromium` |
| Input() doesn't work in CI | Script has timeout fallback for non-interactive environments |

## CI/CD Integration

For automated testing in CI:

```yaml
# .github/workflows/test.yml
jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with: {python-version: '3.12'}
      - run: uv sync --extra playwright --extra dev --extra ocr
      - run: playwright install chromium
      - run: uv run pytest tests/ -q
```

## Files in This Directory

| File | Purpose |
|------|---------|
| `test_browser_agent.py` | Main interactive test script |
| `debug_dom.py` | Debug DOM extraction |
| `debug_form_elements.js` | JS for form element extraction |
| `test_articles/alten-presubmit.png` | Test image with PII |
| `README.md` | This file |