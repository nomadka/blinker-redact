"""The redaction pipeline shared by CLI, HTTP, MCP, and SDK."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from uuid import uuid4

import cv2
import numpy as np

from .config import ProfileConfig, finalize_profile
from .detectors.barcode import BarcodeDetector
from .detectors.base import ImageContext
from .detectors.document import DocumentDetector, DocumentResult
from .detectors.face import FaceDetector
from .detectors.mrz import MtzDetector
from .detectors.ocr import get_text_spans
from .detectors.ocr import warmup as ocr_warmup
from .detectors.plate import PlateDetector
from .detectors.plate import warmup as plate_warmup
from .detectors.qr import QrDetector
from .detectors.regex import find_text_detections
from .detectors.semantic import find_semantic_detections
from .detectors.semantic import warmup as semantic_warmup
from .detectors.signature import SignatureDetector
from .detectors.signature import warmup as signature_warmup
from .errors import DetectorUnavailable, InputError
from .imaging import file_sha256, load_image, save_image
from .manifest import build_manifest, write_manifest
from .redaction import apply_redactions
from .types import (
    Detection,
    TaskResult,
    TaskStatus,
    UsageSummary,
    VerificationResult,
)
from .usage import record_task
from .verify import verify_redaction

_UNIMPLEMENTED = {
    "plate": "license plate",
}


def _task_id() -> str:
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    return f"tsk_{stamp}_{uuid4().hex[:8]}"


def _merge_detections(detections: list[Detection]) -> list[Detection]:
    """Drop near-duplicate boxes per entity, keeping the most confident."""
    grouped: dict[str, list[Detection]] = {}
    for detection in sorted(detections, key=lambda item: item.confidence, reverse=True):
        kept = grouped.setdefault(detection.entity, [])
        if any(
            other.box.iou(detection.box) >= 0.5 or other.box.contains(detection.box)
            for other in kept
        ):
            continue
        kept.append(detection)
    return [item for group in grouped.values() for item in group]


class RedactionEngine:
    def __init__(self, profile: ProfileConfig) -> None:
        self.profile = finalize_profile(profile)
        self._detectors: dict[tuple[str, float], object] = {}
        self._warned_detectors: set[str] = set()

    # ------------------------------------------------------------------ preview
    def preview(self, input_path: Path | str, *, capture_text: bool = False) -> TaskResult:
        started = perf_counter()
        timings: dict[str, float] = {}
        loaded = load_image(input_path)
        timings["load_ms"] = _ms(started)

        ctx = ImageContext(
            image=loaded.image,
            bgr=loaded.bgr,
            width=loaded.width,
            height=loaded.height,
            profile=self.profile,
            capture_text=capture_text,
        )
        detections, detect_timings = self._detect(ctx)
        timings.update(detect_timings)
        timings["total_ms"] = _ms(started)

        return TaskResult(
            task_id=_task_id(),
            status=TaskStatus.COMPLETED,
            profile=self.profile.name,
            input_path=str(loaded.path),
            width=loaded.width,
            height=loaded.height,
            detections=detections,
            verification=VerificationResult(enabled=False, status="skipped"),
            usage=UsageSummary(compute_ms=timings["total_ms"]),
            timings_ms=timings,
            warnings=_dedupe(ctx.warnings),
        )

    # ------------------------------------------------------------------- redact
    def redact(
        self,
        input_path: Path | str,
        output_path: Path | str,
        *,
        capture_text: bool = False,
        verify: bool | None = None,
        manifest: bool | None = None,
    ) -> TaskResult:
        input_path = Path(input_path)
        output_path = Path(output_path)
        if input_path.resolve() == output_path.resolve():
            raise InputError("Output path must differ from the input path")

        started = perf_counter()
        timings: dict[str, float] = {}
        loaded = load_image(input_path)
        timings["load_ms"] = _ms(started)
        input_sha = file_sha256(input_path)

        ctx = ImageContext(
            image=loaded.image,
            bgr=loaded.bgr,
            width=loaded.width,
            height=loaded.height,
            profile=self.profile,
            capture_text=capture_text,
        )

        detect_start = perf_counter()
        detections, detect_timings = self._detect(ctx)
        timings.update(detect_timings)
        timings["detect_total_ms"] = _ms(detect_start)

        redact_start = perf_counter()
        redacted = apply_redactions(loaded.image, detections, self.profile)
        timings["redact_ms"] = _ms(redact_start)

        save_start = perf_counter()
        save_image(redacted, output_path, self.profile.output, loaded.source_suffix)
        timings["save_ms"] = _ms(save_start)
        output_sha = file_sha256(output_path)

        should_verify = self.profile.verification.enabled if verify is None else verify
        verification = VerificationResult(enabled=False, status="skipped")
        if should_verify:
            verify_start = perf_counter()
            redacted_bgr = cv2.cvtColor(np.asarray(redacted), cv2.COLOR_RGB2BGR)
            verification, verify_warnings = verify_redaction(
                np.ascontiguousarray(redacted_bgr),
                loaded.width,
                loaded.height,
                self.profile,
                captured_text=capture_text,
                detections=detections,
            )
            ctx.warnings.extend(verify_warnings)
            timings["verify_ms"] = _ms(verify_start)

        if verification.status == "verified" and (
            self._has_unimplemented_enabled() or ctx.degraded
        ):
            verification.status = "partial"

        timings["total_ms"] = _ms(started)

        if verification.status == "leak_detected":
            status = TaskStatus.LEAK_DETECTED
        elif verification.status == "verified":
            status = TaskStatus.VERIFIED
        else:
            status = TaskStatus.COMPLETED

        result = TaskResult(
            task_id=_task_id(),
            status=status,
            profile=self.profile.name,
            input_path=str(input_path),
            output_path=str(output_path),
            width=loaded.width,
            height=loaded.height,
            detections=detections,
            verification=verification,
            usage=UsageSummary(compute_ms=timings["total_ms"]),
            timings_ms=timings,
            warnings=_dedupe(ctx.warnings),
        )

        return self._finalize(
            result,
            input_path=input_path,
            output_path=output_path,
            input_sha=input_sha,
            output_sha=output_sha,
            capture_text=capture_text,
            manifest=manifest,
        )

    # ----------------------------------------------------------------- redact PDF
    def redact_pdf(
        self,
        input_path: Path | str,
        output_path: Path | str,
        *,
        dpi: int = 200,
        capture_text: bool = False,
        verify: bool | None = None,
        manifest: bool | None = None,
    ) -> TaskResult:
        from .pdf import render_pdf, save_pdf

        input_path = Path(input_path)
        output_path = Path(output_path)
        if input_path.suffix.lower() != ".pdf":
            raise InputError(f"Not a PDF input: {input_path}")
        if output_path.suffix.lower() != ".pdf":
            raise InputError(f"PDF output must end in .pdf, got '{output_path.suffix}'")
        if input_path.resolve() == output_path.resolve():
            raise InputError("Output path must differ from the input path")

        started = perf_counter()
        timings: dict[str, float] = {}
        pages = render_pdf(input_path, dpi=dpi)
        timings["render_ms"] = _ms(started)
        input_sha = file_sha256(input_path)

        all_detections: list[Detection] = []
        warnings: list[str] = []
        degraded: set[str] = set()
        detect_totals: dict[str, float] = {}
        redact_total = 0.0

        for index, loaded in enumerate(pages, start=1):
            ctx = ImageContext(
                image=loaded.image,
                bgr=loaded.bgr,
                width=loaded.width,
                height=loaded.height,
                profile=self.profile,
                capture_text=capture_text,
            )
            detect_start = perf_counter()
            detections, detect_timings = self._detect(ctx)
            detect_totals["detect_total_ms"] = (
                detect_totals.get("detect_total_ms", 0.0) + _ms(detect_start)
            )
            for key, value in detect_timings.items():
                detect_totals[key] = detect_totals.get(key, 0.0) + value
            for detection in detections:
                detection.meta["page"] = index
            all_detections.extend(detections)
            warnings.extend(ctx.warnings)
            degraded.update(ctx.degraded)

            redact_start = perf_counter()
            redacted = apply_redactions(loaded.image, detections, self.profile)
            redact_total += _ms(redact_start)
            loaded.image = redacted
            loaded.bgr = np.ascontiguousarray(
                cv2.cvtColor(np.asarray(redacted), cv2.COLOR_RGB2BGR)
            )

        timings.update({key: round(value, 2) for key, value in detect_totals.items()})
        timings["redact_ms"] = round(redact_total, 2)

        save_start = perf_counter()
        save_pdf(pages, output_path, dpi=dpi, jpeg_quality=self.profile.output.jpeg_quality)
        timings["save_ms"] = _ms(save_start)
        output_sha = file_sha256(output_path)

        should_verify = self.profile.verification.enabled if verify is None else verify
        verification = VerificationResult(enabled=False, status="skipped")
        if should_verify:
            verify_start = perf_counter()
            try:
                written_pages = render_pdf(output_path, dpi=dpi)
                leaks: list[dict] = []
                checked: set[str] = set()
                page_statuses: list[str] = []
                for index, written in enumerate(written_pages, start=1):
                    page_detections = [
                        detection
                        for detection in all_detections
                        if detection.meta.get("page") == index
                    ]
                    page_verification, page_warnings = verify_redaction(
                        written.bgr,
                        written.width,
                        written.height,
                        self.profile,
                        captured_text=capture_text,
                        detections=page_detections,
                    )
                    leaks.extend(page_verification.leaks)
                    checked.update(page_verification.checked_entities)
                    page_statuses.append(page_verification.status)
                    warnings.extend(page_warnings)
                if leaks or "leak_detected" in page_statuses:
                    status_text = "leak_detected"
                elif "verified" in page_statuses:
                    status_text = "verified"
                else:
                    status_text = "skipped"
                verification = VerificationResult(
                    enabled=True,
                    status=status_text,
                    checked_entities=sorted(checked),
                    leaks=leaks,
                )
            except Exception as exc:  # noqa: BLE001 - verification must not lose output
                warnings.append(f"PDF verification failed: {exc}")
            timings["verify_ms"] = _ms(verify_start)

        if verification.status == "verified" and (
            self._has_unimplemented_enabled() or degraded
        ):
            verification.status = "partial"

        timings["total_ms"] = _ms(started)

        if verification.status == "leak_detected":
            status = TaskStatus.LEAK_DETECTED
        elif verification.status == "verified":
            status = TaskStatus.VERIFIED
        else:
            status = TaskStatus.COMPLETED

        result = TaskResult(
            task_id=_task_id(),
            status=status,
            profile=self.profile.name,
            input_path=str(input_path),
            output_path=str(output_path),
            width=pages[0].width,
            height=pages[0].height,
            pages=len(pages),
            detections=all_detections,
            verification=verification,
            usage=UsageSummary(compute_ms=timings["total_ms"]),
            timings_ms=timings,
            warnings=_dedupe(warnings),
        )

        return self._finalize(
            result,
            input_path=input_path,
            output_path=output_path,
            input_sha=input_sha,
            output_sha=output_sha,
            capture_text=capture_text,
            manifest=manifest,
        )

    def _finalize(
        self,
        result: TaskResult,
        *,
        input_path: Path,
        output_path: Path,
        input_sha: str,
        output_sha: str,
        capture_text: bool,
        manifest: bool | None,
    ) -> TaskResult:
        timings = result.timings_ms
        should_manifest = self.profile.output.manifest if manifest is None else manifest
        manifest_file = None
        if should_manifest:
            manifest_start = perf_counter()
            payload = build_manifest(
                result,
                input_path=input_path,
                output_path=output_path,
                profile=self.profile,
                input_sha256=input_sha,
                output_sha256=output_sha,
                capture_text=capture_text,
            )
            manifest_file = write_manifest(output_path, payload)
            result.manifest_path = str(manifest_file)
            timings["manifest_ms"] = _ms(manifest_start)

        try:
            record_task(
                result,
                input_sha256=input_sha,
                output_sha256=output_sha,
                manifest_path=manifest_file,
            )
        except Exception as exc:  # noqa: BLE001 - ledger failures must not lose the output
            result.warnings.append(f"Usage ledger write failed: {exc}")

        return result

    # ------------------------------------------------------------------ detection
    def _has_unimplemented_enabled(self) -> bool:
        return any(
            cfg.enabled and cfg.detector in _UNIMPLEMENTED
            for cfg in self.profile.entities.values()
        )

    def _detect(self, ctx: ImageContext) -> tuple[list[Detection], dict[str, float]]:
        timings: dict[str, float] = {}
        detections: list[Detection] = []
        enabled = self.profile.enabled_entities()
        if not enabled:
            ctx.warnings.append("No entities are enabled for this profile.")

        text_entities = {
            name: cfg for name, cfg in enabled.items() if cfg.detector == "ocr_regex"
        }
        semantic_entities = {
            name: cfg for name, cfg in enabled.items() if cfg.detector == "gliner"
        }
        if text_entities or semantic_entities:
            ocr_start = perf_counter()
            try:
                ctx.ocr_spans = get_text_spans(ctx.bgr, ctx.width, ctx.height)
                timings["ocr_ms"] = _ms(ocr_start)
                if text_entities:
                    regex_start = perf_counter()
                    detections.extend(
                        find_text_detections(
                            ctx.ocr_spans,
                            self.profile,
                            capture_text=ctx.capture_text,
                            entity_names=set(text_entities),
                        )
                    )
                    timings["regex_ms"] = _ms(regex_start)
                if semantic_entities and ctx.ocr_spans:
                    semantic_start = perf_counter()
                    try:
                        detections.extend(
                            find_semantic_detections(
                                ctx.ocr_spans,
                                self.profile,
                                capture_text=ctx.capture_text,
                                entity_names=set(semantic_entities),
                            )
                        )
                    except DetectorUnavailable as exc:
                        ctx.degraded.add("gliner")
                        ctx.warnings.append(str(exc))
                    timings["semantic_ms"] = _ms(semantic_start)
            except DetectorUnavailable as exc:
                timings["ocr_ms"] = _ms(ocr_start)
                ctx.degraded.add("ocr")
                if semantic_entities:
                    ctx.degraded.add("gliner")
                ctx.warnings.append(str(exc))

        detect_start = perf_counter()
        document_result: DocumentResult | None = None
        for name, cfg in enabled.items():
            if cfg.detector in {"ocr_regex", "gliner"}:
                continue
            detector = self._detector_for(cfg.detector, cfg.threshold, ctx)
            if detector is None:
                ctx.degraded.add(cfg.detector)
                continue
            try:
                results = detector.detect(ctx)  # type: ignore[attr-defined]
            except Exception as exc:  # noqa: BLE001 - a detector must not kill the task
                ctx.degraded.add(cfg.detector)
                ctx.warnings.append(
                    f"Detector '{cfg.detector}' for entity '{name}' failed: {exc}"
                )
                continue
            if isinstance(results, DocumentResult):
                # Document detector returns guidance, not detections
                document_result = results
                # Store in context for other detectors to use
                ctx.document_result = document_result
                continue
            for detection in results:
                detection.entity = name
                detection.action = cfg.action
                detections.append(detection)
        timings["detector_ms"] = _ms(detect_start)

        return _merge_detections(detections), timings

    def _detector_for(
        self, detector_name: str, threshold: float, ctx: ImageContext
    ) -> object | None:
        if detector_name == "face":
            key = ("face", threshold)
            if key not in self._detectors:
                self._detectors[key] = FaceDetector(threshold=threshold)
            return self._detectors[key]
        if detector_name == "qr":
            key = ("qr", 0.0)
            if key not in self._detectors:
                self._detectors[key] = QrDetector()
            return self._detectors[key]
        if detector_name == "mrz":
            key = ("mrz", 0.0)
            if key not in self._detectors:
                self._detectors[key] = MtzDetector()
            return self._detectors[key]
        if detector_name == "signature":
            key = ("signature", threshold)
            if key not in self._detectors:
                self._detectors[key] = SignatureDetector(threshold=threshold)
            return self._detectors[key]
        if detector_name == "plate":
            key = ("plate", threshold)
            if key not in self._detectors:
                self._detectors[key] = PlateDetector(threshold=threshold)
            return self._detectors[key]
        if detector_name == "barcode":
            key = ("barcode", 0.0)
            if key not in self._detectors:
                self._detectors[key] = BarcodeDetector()
            return self._detectors[key]
        if detector_name == "document":
            key = ("document", threshold)
            if key not in self._detectors:
                self._detectors[key] = DocumentDetector(threshold=threshold)
            return self._detectors[key]

        label = _UNIMPLEMENTED.get(detector_name, detector_name)
        if detector_name not in self._warned_detectors:
            self._warned_detectors.add(detector_name)
            ctx.warnings.append(
                f"Detector '{label}' is not implemented yet; related entities were skipped."
            )
        return None

    # --------------------------------------------------------------------- warmup
    def warmup(self) -> None:
        """Load models ahead of the first task (server startup, benchmarks)."""
        if any(
            cfg.enabled and cfg.detector in {"ocr_regex", "gliner"}
            for cfg in self.profile.entities.values()
        ):
            ocr_warmup()
        if any(cfg.enabled and cfg.detector == "gliner" for cfg in self.profile.entities.values()):
            semantic_warmup()
        if any(cfg.enabled and cfg.detector == "signature" for cfg in self.profile.entities.values()):
            signature_warmup()
        if any(cfg.enabled and cfg.detector == "plate" for cfg in self.profile.entities.values()):
            plate_warmup()
        if any(cfg.enabled and cfg.detector == "document" for cfg in self.profile.entities.values()):
            from .detectors.document import warmup as document_warmup
            document_warmup()
        blank = np.full((64, 64, 3), 255, dtype=np.uint8)
        from PIL import Image

        image = Image.new("RGB", (64, 64), (255, 255, 255))
        ctx = ImageContext(
            image=image,
            bgr=blank,
            width=64,
            height=64,
            profile=self.profile,
        )
        for cfg in self.profile.enabled_entities().values():
            if cfg.detector in {"face", "qr", "mrz", "signature", "plate", "barcode", "document"}:
                detector = self._detector_for(cfg.detector, cfg.threshold, ctx)
                if detector is not None:
                    detector.detect(ctx)  # type: ignore[attr-defined]


def _ms(started: float) -> float:
    return round((perf_counter() - started) * 1000, 2)


def _dedupe(items: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if item not in seen:
            seen.add(item)
            result.append(item)
    return result
