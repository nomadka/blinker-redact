"""Semantic PII detection over OCR text with GLiNER.

The model is optional (`semantic` extra) and always loaded from a local
directory. Redaction never downloads weights: use
`bkr models download --semantic` first.

This detector classifies existing OCR spans instead of predicting pixels, so
its boxes are derived from the originating OCR box. That keeps redaction
geometry aligned with what was actually read.
"""

from __future__ import annotations

import importlib.util
import threading
from pathlib import Path

from ..errors import DetectorUnavailable
from ..paths import model_dir, repo_model_dir
from ..types import Detection, TextSpan
from .base import ImageContext

SEMANTIC_MODEL_DIR = "gliner-pii-edge-v1.0"
SEMANTIC_HF_REPO = "knowledgator/gliner-pii-edge-v1.0"
SEMANTIC_ONNX_FILE = "onnx/model_quint8.onnx"
SEMANTIC_FILES = (
    "gliner_config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    SEMANTIC_ONNX_FILE,
)
INSTALL_HINT = (
    "Install it with: uv sync --extra semantic, then download the model with: "
    "bkr models download --semantic"
)

_LOCK = threading.Lock()
_MODEL = None
_LOAD_ERROR: str | None = None


def candidate_model_dirs() -> list[Path]:
    return [
        model_dir() / SEMANTIC_MODEL_DIR,
        repo_model_dir() / SEMANTIC_MODEL_DIR,
    ]


def resolve_model_dir() -> Path | None:
    """Return the first local model directory containing all required files."""
    for directory in candidate_model_dirs():
        if all((directory / name).is_file() for name in SEMANTIC_FILES):
            return directory
    return None


def unavailability_reason() -> str | None:
    if importlib.util.find_spec("gliner") is None:
        return f"GLiNER is not installed. {INSTALL_HINT}"
    if importlib.util.find_spec("onnxruntime") is None:
        return f"onnxruntime is not installed. {INSTALL_HINT}"
    if resolve_model_dir() is None:
        return (
            "GLiNER PII model is not present locally. "
            f"Run: bkr models download --semantic (expected in {candidate_model_dirs()[0]})"
        )
    return None


def is_available() -> bool:
    return unavailability_reason() is None


def load_model():
    """Load the local ONNX GLiNER model once per process."""
    global _MODEL, _LOAD_ERROR
    if _MODEL is not None:
        return _MODEL
    if _LOAD_ERROR is not None:
        raise DetectorUnavailable(_LOAD_ERROR)

    reason = unavailability_reason()
    if reason is not None:
        raise DetectorUnavailable(reason)

    with _LOCK:
        if _MODEL is not None:
            return _MODEL
        if _LOAD_ERROR is not None:
            raise DetectorUnavailable(_LOAD_ERROR)
        directory = resolve_model_dir()
        if directory is None:  # pragma: no cover - guarded above
            raise DetectorUnavailable("GLiNER PII model is not present locally.")
        try:
            from gliner import GLiNER  # type: ignore[import-not-found]

            _MODEL = GLiNER.from_pretrained(
                str(directory),
                load_onnx_model=True,
                onnx_model_file=SEMANTIC_ONNX_FILE,
                local_files_only=True,
                map_location="cpu",
            )
        except Exception as exc:  # noqa: BLE001 - surface any load failure clearly
            _LOAD_ERROR = f"GLiNER model could not be loaded: {exc}. {INSTALL_HINT}"
            raise DetectorUnavailable(_LOAD_ERROR) from exc
    return _MODEL


def warmup() -> None:
    """Load the model and run one tiny inference so ONNX is initialized."""
    model = load_model()
    model.inference(["Name"], ["person name"], threshold=0.5, batch_size=1)


class SemanticDetector:
    """Classify OCR spans for one entity's label set."""

    name = "gliner"

    def __init__(
        self,
        labels: list[str],
        *,
        threshold: float = 0.45,
        batch_size: int = 8,
        min_chars: int = 2,
        deny_labels: list[str] | None = None,
    ) -> None:
        self.labels = [label for label in labels if label.strip()]
        self.threshold = threshold
        self.batch_size = max(1, batch_size)
        self.min_chars = max(1, min_chars)
        self.deny_labels = [term.lower() for term in (deny_labels or []) if term.strip()]

    def available(self) -> bool:
        return is_available() and bool(self.labels)

    def detect(self, ctx: ImageContext) -> list[Detection]:
        return self.detect_spans(
            ctx.ocr_spans or [],
            capture_text=ctx.capture_text,
            warnings=ctx.warnings,
        )

    def detect_spans(
        self,
        spans: list[TextSpan],
        *,
        capture_text: bool = False,
        warnings: list[str] | None = None,
    ) -> list[Detection]:
        if not self.labels:
            if warnings is not None:
                warnings.append(
                    "Semantic entity has no labels configured; it was skipped."
                )
            return []
        texts = [span.text for span in spans if span.text.strip()]
        if not texts:
            return []

        model = load_model()
        try:
            results = model.inference(
                texts,
                self.labels,
                threshold=self.threshold,
                batch_size=self.batch_size,
            )
        except Exception as exc:  # noqa: BLE001 - one bad batch must not kill the task
            raise DetectorUnavailable(f"GLiNER inference failed: {exc}") from exc

        detections: list[Detection] = []
        for span, entities in zip(spans, results, strict=False):
            if not span.text.strip():
                continue
            for entity in entities:
                label = str(entity.get("label", ""))
                if label not in self.labels:
                    continue
                score = float(entity.get("score", 0.0))
                if score < self.threshold:
                    continue
                start = int(entity.get("start", 0))
                end = int(entity.get("end", 0))
                start, end = _trim_offsets(span.text, start, end)
                if end - start < self.min_chars:
                    continue
                value = span.text[start:end]
                if not value.strip():
                    continue
                # Check deny list
                if self._is_denied(value):
                    continue
                detections.append(
                    Detection(
                        entity="",
                        box=span.sub_box(start, end),
                        confidence=score,
                        source=f"gliner:{label}",
                        text=value if capture_text else None,
                        meta={"detector": "gliner", "label": label},
                    )
                )
        return detections

    def _is_denied(self, value: str) -> bool:
        """Check if the detected value contains any denied term."""
        if not self.deny_labels:
            return False
        val_lower = value.lower()
        return any(term in val_lower for term in self.deny_labels)


def _trim_offsets(text: str, start: int, end: int) -> tuple[int, int]:
    start = max(0, min(len(text), start))
    end = max(start, min(len(text), end))
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return start, end


def find_semantic_detections(
    spans: list[TextSpan],
    profile,
    *,
    capture_text: bool = False,
    entity_names: set[str] | None = None,
) -> list[Detection]:
    """Run every enabled semantic entity in a profile over OCR spans."""
    # Collect all deny labels from semantic entities to pre-filter spans
    all_deny_labels: list[str] = []
    for entity_name, cfg in profile.entities.items():
        if not cfg.enabled or cfg.detector != "gliner":
            continue
        if entity_names is not None and entity_name not in entity_names:
            continue
        all_deny_labels.extend(cfg.options.get("deny_labels", []))
    all_deny_labels = [term.lower() for term in all_deny_labels if term.strip()]

    # Pre-filter spans: remove those that are clearly non-PII (e.g., academic headers)
    # This prevents GLiNER batch inference from being confused by strong non-PII text
    if all_deny_labels:
        filtered_spans = [
            span for span in spans
            if not any(term in span.text.lower() for term in all_deny_labels)
        ]
    else:
        filtered_spans = spans

    detections: list[Detection] = []
    for entity_name, cfg in profile.entities.items():
        if not cfg.enabled or cfg.detector != "gliner":
            continue
        if entity_names is not None and entity_name not in entity_names:
            continue
        labels = cfg.labels or [entity_name.replace("_", " ")]
        deny_labels = cfg.options.get("deny_labels", [])
        detector = SemanticDetector(
            labels,
            threshold=cfg.threshold,
            batch_size=int(cfg.options.get("batch_size", 8)),
            min_chars=int(cfg.options.get("min_chars", 2)),
            deny_labels=deny_labels,
        )
        for detection in detector.detect_spans(filtered_spans, capture_text=capture_text):
            detection.entity = entity_name
            detection.action = cfg.action
            detections.append(detection)
    return detections
