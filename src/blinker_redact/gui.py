#!/usr/bin/env python3
"""
Blinker Redaction GUI - local web interface for PII redaction.

Launch with: `blinker-gui` (or `uv run blinker-gui`).
The URL is printed on startup so it can be reopened if the tab is closed.
"""

from __future__ import annotations

import base64
import html as html_lib
import json
import mimetypes
import os
import posixpath
import re
import tempfile
import threading
import time
import webbrowser
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import typer
import uvicorn
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from markdown_it import MarkdownIt
from pydantic import BaseModel, Field

from blinker_redact.batch import BatchFilterConfig, redact_batch_sync
from blinker_redact.config import (
    PACKAGE_PROFILE_DIR,
    list_profiles,
    load_profile,
    save_profile,
)
from blinker_redact.engine import RedactionEngine
from blinker_redact.paths import profiles_dir

FRONTEND_DIR = Path(__file__).parent / "gui_static"
BUILTIN_PROFILE_NAMES = {p.stem for p in PACKAGE_PROFILE_DIR.glob("*.y*ml")}
PROFILE_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
ALLOWED_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".pdf"}

# markdown-it-py ships with Rich, so no extra dependency is required.
_MARKDOWN = MarkdownIt("commonmark", {"html": False}).enable(["table", "strikethrough"])


# ─── Data Models ──────────────────────────────────────────────────────────────


class EntityConfigModel(BaseModel):
    enabled: bool = True
    threshold: float = Field(default=0.5, ge=0.0, le=1.0)
    action: Literal["fill", "blur", "pixelate"] = "fill"


class ProfileCreateRequest(BaseModel):
    name: str
    extends: str | None = None
    entities: dict[str, EntityConfigModel]
    description: str = ""


class BatchConfigModel(BaseModel):
    input_dir: str
    output_dir: str
    profile: str = "screenshot-default"
    extensions: list[str] = Field(default_factory=lambda: [".png", ".jpg", ".jpeg", ".pdf"])
    recursive: bool = False
    max_depth: int | None = Field(default=None, ge=0)
    include_patterns: list[str] = Field(default_factory=list)
    exclude_patterns: list[str] = Field(default_factory=list)
    include_regex: str | None = None
    exclude_regex: str | None = None
    modified_after: str | None = None
    modified_before: str | None = None
    max_files: int | None = Field(default=None, ge=1)
    skip_existing: bool = True


# ─── Entity Metadata (for UI) ─────────────────────────────────────────────────

ENTITY_INFO = {
    "person_name": {
        "label": "Person Name",
        "description": (
            "Human names (first, last, middle) found in free text via semantic "
            "analysis (GLiNER). Requires the semantic extra."
        ),
        "recommended_threshold": 0.60,
        "redaction_method": "Opaque fill over the name text region",
    },
    "email": {
        "label": "Email Address",
        "description": "Standard email formats (user@domain.tld), matched with a regex.",
        "recommended_threshold": 0.50,
        "redaction_method": "Opaque fill over the email string",
    },
    "phone": {
        "label": "Phone Number",
        "description": "Regex matching common phone formats (+1 555-123-4567, (555) 123-4567, etc.).",
        "recommended_threshold": 0.50,
        "redaction_method": "Opaque fill over the phone number",
    },
    "credit_card": {
        "label": "Credit Card",
        "description": (
            "Regex plus Luhn checksum validation for major card brands "
            "(Visa, Mastercard, Amex, etc.)."
        ),
        "recommended_threshold": 0.50,
        "redaction_method": "Opaque fill over the full card number",
    },
    "jwt": {
        "label": "JWT Token",
        "description": "JSON Web Tokens (eyJ... format) with base64url-encoded segments.",
        "recommended_threshold": 0.50,
        "redaction_method": "Opaque fill over the entire token",
    },
    "api_key": {
        "label": "API Key / Secret",
        "description": (
            "Known API key formats such as OpenAI (sk-), AWS access keys, "
            "GitHub tokens, and Slack tokens."
        ),
        "recommended_threshold": 0.50,
        "redaction_method": "Opaque fill over the key value",
    },
    "ip_address": {
        "label": "IP Address",
        "description": "IPv4 and IPv6 addresses (192.168.1.1, 2001:db8::1).",
        "recommended_threshold": 0.50,
        "redaction_method": "Opaque fill over the IP address",
    },
    "mac_address": {
        "label": "MAC Address",
        "description": "Network hardware addresses (00:1A:2B:3C:4D:5E or 00-1A-2B-3C-4D-5E).",
        "recommended_threshold": 0.50,
        "redaction_method": "Opaque fill over the MAC address",
    },
    "url_secret": {
        "label": "URL with Secrets",
        "description": "URLs carrying token, key, secret, or password query parameters.",
        "recommended_threshold": 0.50,
        "redaction_method": "Opaque fill over the sensitive parameter",
    },
    "face": {
        "label": "Face",
        "description": "Human faces detected by the OpenCV YuNet neural network.",
        "recommended_threshold": 0.70,
        "redaction_method": "Opaque fill (or blur/pixelate if chosen) over the face box",
    },
    "qr_code": {
        "label": "QR Code",
        "description": "QR codes detected by OpenCV; decoded content is checked as well.",
        "recommended_threshold": 0.50,
        "redaction_method": "Opaque fill over the QR code region",
    },
    "address": {
        "label": "Physical Address",
        "description": "Postal addresses found via semantic analysis (GLiNER).",
        "recommended_threshold": 0.70,
        "redaction_method": "Opaque fill over the address text",
    },
    "medical_record": {
        "label": "Medical Record Number",
        "description": "Medical record numbers and patient IDs found via semantic analysis.",
        "recommended_threshold": 0.35,
        "redaction_method": "Opaque fill over the MRN",
    },
    "passport": {
        "label": "Passport / MRZ",
        "description": "Passport machine-readable zone (MRZ) lines, e.g. TD1/TD2/TD3 formats.",
        "recommended_threshold": 0.50,
        "redaction_method": "Opaque fill over the MRZ lines",
    },
    "license_plate": {
        "label": "License Plate",
        "description": "Vehicle license plates detected by the plate model.",
        "recommended_threshold": 0.45,
        "redaction_method": "Opaque fill (or blur/pixelate if chosen) over the plate",
    },
    "barcode": {
        "label": "Barcode",
        "description": "1D/2D barcodes (EAN, UPC, Code128, DataMatrix) via ZXing.",
        "recommended_threshold": 0.50,
        "redaction_method": "Opaque fill over the barcode region",
    },
    "signature": {
        "label": "Signature",
        "description": "Handwritten signatures detected by the signature model.",
        "recommended_threshold": 0.30,
        "redaction_method": "Opaque fill (or blur/pixelate if chosen) over the signature",
    },
}


ENTITY_EXAMPLES = {
    "person_name": "Alice Johnson",
    "email": "alice.johnson@example.com",
    "phone": "+1 415 555 0134",
    "credit_card": "4111 1111 1111 1111 (test number)",
    "jwt": "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abc123",
    "api_key": "sk-proj-abcdefghijklmnopqrstuvwxyz123456",
    "ip_address": "192.168.1.42",
    "mac_address": "00:1A:2B:3C:4D:5E",
    "url_secret": "https://api.example.com/v1?token=secret-value",
    "face": "A profile photo or avatar in a screenshot",
    "qr_code": "A QR code containing a vCard or payment link",
    "address": "221B Baker Street, London NW1 6XE",
    "medical_record": "MRN-2024-0042",
    "passport": "P<GBRJOHNSON<<ALICE<<<<<<<<<<<<<<<<<<<<<<",
    "license_plate": "AB12 CDE",
    "barcode": "EAN-13 4006381333931",
    "signature": "A handwritten signature on a contract",
}


# ─── Helpers ──────────────────────────────────────────────────────────────────


def _validate_profile_name(name: str) -> str:
    name = name.strip()
    if not PROFILE_NAME_RE.match(name):
        raise HTTPException(
            400,
            "Profile name must start with a letter or number and may only contain "
            "letters, numbers, dots, dashes, and underscores (max 64 characters).",
        )
    if name in BUILTIN_PROFILE_NAMES:
        raise HTTPException(
            400,
            f"'{name}' is reserved by a built-in profile. Choose a different name.",
        )
    return name


def _parse_datetime(value: str | None) -> datetime | None:
    if not value:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.astimezone()  # interpret as local time
    return parsed.astimezone(UTC)


def _read_manifest(result) -> dict | None:
    if not result.manifest_path:
        return None
    path = Path(result.manifest_path)
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


# ─── Documentation ────────────────────────────────────────────────────────────


def _docs_dir() -> Path | None:
    """Find the repository or packaged docs directory."""
    candidates: list[Path] = []
    override = os.environ.get("BLINKER_REDACT_DOCS_DIR")
    if override:
        candidates.append(Path(override).expanduser())
    candidates.extend(
        [
            Path(__file__).resolve().parents[2] / "docs",
            Path.cwd() / "docs",
            Path(__file__).resolve().parent / "docs",
        ]
    )
    for candidate in candidates:
        if candidate.is_dir() and any(candidate.glob("*.md")):
            return candidate
    return None


def _docs_catalog() -> dict[str, Path]:
    docs_dir = _docs_dir()
    if docs_dir is None:
        return {}

    catalog = {
        path.relative_to(docs_dir).with_suffix("").as_posix(): path
        for path in sorted(docs_dir.rglob("*.md"))
    }
    readme = docs_dir.parent / "README.md"
    if readme.is_file():
        catalog["readme"] = readme
    return catalog


def _doc_title(text: str, fallback: str) -> str:
    match = re.search(r"^#\s+(.+?)\s*$", text, re.MULTILINE)
    return re.sub(r"[`*_]", "", match.group(1)).strip() if match else fallback


def _doc_description(text: str) -> str:
    started = False
    in_fence = False
    parts: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not started:
            started = stripped.startswith("# ")
            continue
        if stripped.startswith("```"):
            in_fence = not in_fence
            if parts:
                break
            continue
        if in_fence:
            continue
        if not stripped:
            if parts:
                break
            continue
        if line[:1].isspace():
            if parts:
                break
            continue
        if (
            stripped.startswith(("#", "|", ">", "<"))
            or re.match(r"[-*+]\s", stripped)
            or re.match(r"\d+\.\s", stripped)
        ):
            if parts:
                break
            continue
        parts.append(stripped)

    description = re.sub(r"[`*_]", "", " ".join(parts))
    if len(description) > 150:
        description = description[:147].rsplit(" ", 1)[0] + "..."
    return description


def _docs_images_dir() -> Path | None:
    """Find the optional docs/images directory next to the docs pages."""
    docs_dir = _docs_dir()
    if docs_dir is None:
        return None
    images_dir = docs_dir / "images"
    return images_dir if images_dir.is_dir() else None


_DOC_LINK_RE = re.compile(r'href="([^"]+?\.md)(#[^"]*)?"')
_DOC_IMAGE_RE = re.compile(r'(<img\b[^>]*?\bsrc=")([^"]+)(")', re.IGNORECASE)
_HEADING_RE = re.compile(r"<h([1-6])>(.*?)</h\1>", re.DOTALL)
_TOC_HEADING_RE = re.compile(
    r'<h([23])\b[^>]*\bid="([^"]+)"[^>]*>(.*?)</h\1>', re.DOTALL
)


def _doc_slug_for_href(
    href: str, current_slug: str, catalog: dict[str, Path]
) -> str | None:
    raw = href.split("#", 1)[0]
    if "://" in raw or not raw.endswith(".md"):
        return None
    raw = raw.lstrip("/")

    if current_slug == "readme":
        resolved = posixpath.normpath(raw)
        candidates = [resolved]
        if resolved.startswith("docs/"):
            candidates.append(resolved[5:])
    else:
        resolved = posixpath.normpath(
            posixpath.join(posixpath.dirname(current_slug), raw)
        )
        if resolved == "../README.md":
            candidates = ["readme"]
        else:
            candidates = [resolved]
            if resolved.startswith("../"):
                candidates.append(resolved[3:])
            if resolved.startswith("docs/"):
                candidates.append(resolved[5:])

    for candidate in candidates:
        if candidate == "readme":
            slug = "readme"
        else:
            slug = candidate[:-3] if candidate.lower().endswith(".md") else candidate
        if slug in catalog:
            return slug
    return None


def _rewrite_doc_links(html: str, current_slug: str, catalog: dict[str, Path]) -> str:
    def replace(match: re.Match[str]) -> str:
        href = match.group(1)
        fragment = (match.group(2) or "#")[1:]
        slug = _doc_slug_for_href(href, current_slug, catalog)
        if not slug:
            return match.group(0)
        rewritten = f'href="#" data-doc="{slug}"'
        if fragment:
            rewritten += f' data-fragment="{fragment}"'
        return rewritten

    return _DOC_LINK_RE.sub(replace, html)


def _rewrite_doc_images(html: str, current_slug: str) -> str:
    """Point local docs images at the mounted asset route."""
    images_dir = _docs_images_dir()
    if images_dir is None:
        return html
    known = {
        path.relative_to(images_dir).as_posix()
        for path in images_dir.rglob("*")
        if path.is_file()
    }
    if not known:
        return html

    def replace(match: re.Match[str]) -> str:
        src = match.group(2).strip()
        if not src or "://" in src or src.startswith(("data:", "/", "#")):
            return match.group(0)
        if current_slug == "readme":
            relative = posixpath.normpath(src)
            if relative.startswith("docs/"):
                relative = relative[5:]
        else:
            relative = posixpath.normpath(
                posixpath.join(posixpath.dirname(current_slug), src)
            )
        if not relative.startswith("images/"):
            return match.group(0)
        asset = relative[len("images/") :]
        if asset not in known:
            return match.group(0)
        return f'{match.group(1)}/docs-images/{asset}{match.group(3)}'

    return _DOC_IMAGE_RE.sub(replace, html)


def _add_heading_ids(html: str) -> str:
    used: dict[str, int] = {}

    def replace(match: re.Match[str]) -> str:
        level, inner = match.group(1), match.group(2)
        text = re.sub(r"<[^>]+>", "", inner)
        slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "section"
        count = used.get(slug, 0)
        used[slug] = count + 1
        if count:
            slug = f"{slug}-{count + 1}"
        return f'<h{level} id="{slug}">{inner}</h{level}>'

    return _HEADING_RE.sub(replace, html)


def _doc_summary(slug: str, path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if slug in {"readme", "README"}:
        category = "Overview"
    elif slug.startswith("adr/"):
        category = "Architecture decisions"
    else:
        category = "Guides"
    return {
        "slug": slug,
        "title": _doc_title(text, slug),
        "description": _doc_description(text),
        "category": category,
    }


def _doc_sort_key(doc: dict) -> tuple[int, int, str]:
    slug = doc["slug"]
    if slug == "README":
        return (0, 0, slug)
    if slug == "readme":
        return (0, 1, slug)
    if slug.startswith("adr/"):
        return (2, 0 if slug.endswith("README") else 1, slug)
    return (1, 0, slug)


# ─── FastAPI App ──────────────────────────────────────────────────────────────


@asynccontextmanager
async def lifespan(app: FastAPI):
    yield


app = FastAPI(
    title="Blinker Redaction GUI",
    description="Web UI for local-first PII redaction",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=FRONTEND_DIR), name="static")

DOCS_IMAGES_DIR = _docs_images_dir()
if DOCS_IMAGES_DIR is not None:
    app.mount(
        "/docs-images",
        StaticFiles(directory=DOCS_IMAGES_DIR),
        name="docs-images",
    )


# ─── API Endpoints ────────────────────────────────────────────────────────────


@app.get("/", response_class=HTMLResponse)
async def index():
    """Serve the main GUI page."""
    index_file = FRONTEND_DIR / "index.html"
    if index_file.exists():
        return HTMLResponse(
            index_file.read_text(encoding="utf-8"),
            headers={"Cache-Control": "no-store"},
        )
    return HTMLResponse("<h1>GUI assets are missing (gui_static/index.html).</h1>")


@app.get("/api/entity-info")
async def get_entity_info():
    """Get all entity metadata and worked examples for the UI."""
    return {
        key: {**info, "example": ENTITY_EXAMPLES.get(key, "")}
        for key, info in ENTITY_INFO.items()
    }


@app.get("/api/profiles")
async def get_profiles():
    """List all available profiles with their merged configs."""
    result = {}
    for name in list_profiles():
        try:
            profile = load_profile(name)
            result[name] = {
                "name": profile.name,
                "description": profile.description,
                "builtin": name in BUILTIN_PROFILE_NAMES,
                "extends": profile.extends,
                "entities": {
                    key: {
                        "enabled": entity.enabled,
                        "threshold": entity.threshold,
                        "action": entity.action,
                    }
                    for key, entity in profile.entities.items()
                },
                "verification": {
                    "enabled": profile.verification.enabled,
                    "mode": profile.verification.mode,
                },
            }
        except Exception as exc:  # noqa: BLE001 - surface broken profiles in the UI
            result[name] = {"error": str(exc), "builtin": name in BUILTIN_PROFILE_NAMES}
    return result


@app.post("/api/profiles")
async def create_profile(request: ProfileCreateRequest):
    """Create or update a custom profile."""
    name = _validate_profile_name(request.name)
    extends = (request.extends or "base").strip()

    try:
        base = load_profile(extends)
    except Exception as exc:  # noqa: BLE001 - bad base profile is a client error
        raise HTTPException(400, f"Cannot extend profile '{extends}': {exc}") from exc

    # Persist a fully merged profile so the file stays valid even if the base changes.
    data = base.model_dump(mode="json")
    data.pop("name", None)
    data["extends"] = extends
    data["description"] = request.description.strip() or f"Custom profile based on {extends}."

    entities = data.setdefault("entities", {})
    for key, entity in request.entities.items():
        if key not in entities:
            raise HTTPException(
                400,
                f"Entity '{key}' is not defined in profile '{extends}'.",
            )
        entities[key]["enabled"] = entity.enabled
        entities[key]["threshold"] = entity.threshold
        entities[key]["action"] = entity.action

    if not any(entity.get("enabled") for entity in entities.values()):
        raise HTTPException(400, "Enable at least one entity before saving the profile.")

    path = save_profile(name, data, extends=extends)
    return {"success": True, "name": name, "path": str(path)}


@app.delete("/api/profiles/{name}")
async def delete_profile(name: str):
    """Delete a custom profile (built-in profiles are read-only)."""
    if name in BUILTIN_PROFILE_NAMES:
        raise HTTPException(400, "Built-in profiles cannot be deleted.")
    if not PROFILE_NAME_RE.match(name):
        raise HTTPException(400, "Invalid profile name.")

    for suffix in (".yaml", ".yml"):
        path = profiles_dir() / f"{name}{suffix}"
        if path.is_file():
            path.unlink()
            return {"success": True}

    raise HTTPException(404, "Custom profile not found.")


@app.get("/api/docs")
async def get_docs():
    """List the documentation pages bundled with this install."""
    catalog = _docs_catalog()
    if not catalog:
        return {"available": False, "docs": []}

    docs = []
    for slug, path in catalog.items():
        try:
            docs.append(_doc_summary(slug, path))
        except OSError:
            continue
    docs.sort(key=_doc_sort_key)
    return {"available": True, "docs": docs}


@app.get("/api/docs/{slug:path}")
async def get_doc(slug: str):
    """Render one documentation page to HTML with in-app links."""
    catalog = _docs_catalog()
    path = catalog.get(slug)
    if path is None:
        raise HTTPException(404, "Documentation page not found.")

    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise HTTPException(404, "Documentation page not found.") from exc

    body = _add_heading_ids(_MARKDOWN.render(text))
    # The page header already shows the title; drop the duplicate leading H1.
    body = re.sub(r"^\s*<h1\b[^>]*>.*?</h1>\s*", "", body, count=1, flags=re.DOTALL)
    body = _rewrite_doc_links(body, slug, catalog)
    body = _rewrite_doc_images(body, slug)

    toc = []
    for match in _TOC_HEADING_RE.finditer(body):
        level = int(match.group(1))
        heading_id = html_lib.unescape(match.group(2))
        label = html_lib.unescape(re.sub(r"<[^>]+>", "", match.group(3))).strip()
        if label:
            toc.append({"level": level, "text": label, "id": heading_id})

    summary = _doc_summary(slug, path)
    return {
        "slug": slug,
        "title": summary["title"],
        "description": summary["description"],
        "category": summary["category"],
        "html": body,
        "toc": toc,
    }


@app.post("/api/redact/file")
async def redact_file(
    file: UploadFile = File(...),
    profile: str = Form("screenshot-default"),
    capture_text: bool = Form(False),
):
    """Redact a single uploaded image or PDF."""
    filename = Path(file.filename or "upload").name
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_SUFFIXES:
        raise HTTPException(
            400,
            f"Unsupported file type '{suffix or 'unknown'}'. "
            f"Allowed: {', '.join(sorted(ALLOWED_SUFFIXES))}",
        )

    try:
        payload = await file.read()
        with tempfile.TemporaryDirectory(prefix="blinker-gui-") as tmp:
            input_path = Path(tmp) / f"input{suffix}"
            output_path = Path(tmp) / f"redacted{suffix}"
            input_path.write_bytes(payload)

            engine = RedactionEngine(load_profile(profile))
            if suffix == ".pdf":
                result = engine.redact_pdf(
                    input_path,
                    output_path,
                    capture_text=capture_text,
                    verify=True,
                )
            else:
                result = engine.redact(
                    input_path,
                    output_path,
                    capture_text=capture_text,
                    verify=True,
                )

            output_bytes = output_path.read_bytes()
            content_type = mimetypes.guess_type(output_path.name)[0] or "application/octet-stream"
            manifest = _read_manifest(result)

        return {
            "success": True,
            "status": result.status.value,
            "verification": result.verification.status,
            "redacted_base64": base64.b64encode(output_bytes).decode("ascii"),
            "content_type": content_type,
            "output_filename": f"redacted-{filename}",
            "entities": [
                {
                    "type": detection.entity,
                    "text": detection.text if capture_text else None,
                    "confidence": detection.confidence,
                    "bbox": {
                        "x": detection.box.x,
                        "y": detection.box.y,
                        "w": detection.box.w,
                        "h": detection.box.h,
                    },
                }
                for detection in (result.detections or [])
            ],
            "manifest": manifest,
            "warnings": result.warnings,
        }
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - return engine errors to the UI
        raise HTTPException(500, str(exc)) from exc


@app.post("/api/redact/batch")
def redact_batch_endpoint(config: BatchConfigModel):
    """Batch redact files in a directory."""
    input_dir = Path(config.input_dir).expanduser()
    output_dir = Path(config.output_dir).expanduser()
    if not input_dir.is_dir():
        raise HTTPException(400, f"Input directory does not exist: {input_dir}")

    try:
        filter_config = BatchFilterConfig(
            extensions=config.extensions,
            recursive=config.recursive,
            max_depth=config.max_depth,
            include_patterns=config.include_patterns,
            exclude_patterns=config.exclude_patterns,
            include_regex=config.include_regex,
            exclude_regex=config.exclude_regex,
            modified_after=_parse_datetime(config.modified_after),
            modified_before=_parse_datetime(config.modified_before),
            max_files=config.max_files,
            skip_existing=config.skip_existing,
        )
        result = redact_batch_sync(
            input_dir,
            output_dir,
            profile_name=config.profile,
            filter_config=filter_config,
        )
        return result.to_dict()
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - return batch errors to the UI
        raise HTTPException(500, str(exc)) from exc


# ─── CLI Entry Point ──────────────────────────────────────────────────────────


def run_gui(
    host: str = typer.Option("127.0.0.1", "--host", help="Host to bind."),
    port: int = typer.Option(8080, "--port", "-p", help="Port to listen on."),
    open_browser: bool = typer.Option(
        True, "--browser/--no-browser", help="Open the GUI in a browser automatically."
    ),
    reload: bool = typer.Option(False, "--reload", help="Auto-reload for development."),
) -> None:
    """
    Launch the Blinker Redaction GUI server.
    """
    display_host = "localhost" if host in {"127.0.0.1", "0.0.0.0"} else host
    url = f"http://{display_host}:{port}"

    print("=" * 64)
    print("  Blinker Redaction GUI")
    print(f"  Open: {url}")
    print("  Ctrl+C to stop. Reopen the same URL if the tab is closed.")
    print("=" * 64, flush=True)

    if open_browser:

        def open_browser_delayed() -> None:
            time.sleep(1.5)
            webbrowser.open(url)

        threading.Thread(target=open_browser_delayed, daemon=True).start()

    uvicorn.run(
        "blinker_redact.gui:app",
        host=host,
        port=port,
        reload=reload,
        log_level="info",
    )


def main() -> None:
    """CLI entry point for the `blinker-gui` command."""
    typer.run(run_gui)


if __name__ == "__main__":
    main()
