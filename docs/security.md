# Security model

Blinker is a best-effort PII redaction tool, not a certified anonymization
system. This page states what it guarantees, what it does not, and how to use it
without creating a false sense of safety.

## Local-first guarantee

- Detection and redaction run entirely on the local machine.
- At redaction time, no image, text, or metadata is sent over the network.
- No telemetry, analytics, crash reporting, or remote logging exists.
- `bkr models download` accesses GitHub once to fetch the YuNet face model.
  Python extras and their model weights are fetched by `uv`/pip at install time.
- Future cloud LLM support will be **opt-in**, disabled by default, and recorded
  in the token ledger. It does not exist in 0.1.0.

If you need an air-gapped deployment, pre-populate the model directory and
install all Python packages in advance. After that, Blinker runs offline.

## What is stripped

### Images

Every output image is created as a new RGB image, then encoded. This removes:

- EXIF, including GPS, camera make/model, timestamps, and orientation tags;
- XMP, IPTC, ICC profiles, comments, and vendor chunks;
- embedded thumbnails and the original file's container metadata.

EXIF orientation is applied to the pixels before stripping, so the result is
upright. Transparency is flattened during RGB conversion.

### PDFs

PDFs are rasterized and rebuilt as image-only documents. The output has:

- no text layer;
- no annotations, forms, attachments, bookmarks, or embedded files;
- blank Title/Author/Subject/Creator/Producer/Keywords metadata.

Anything that exists only in the PDF object model is not carried over. The
output is a new document, not an edited copy. See
[PDF](pdf.md) and [ADR-006](adr/ADR-006-pdf-rebuild.md).

### Manifests

By default, manifests omit matched text. Raw strings are included only with
`--capture-text`, which also includes MRZ fields and leak text. Manifests still
contain file paths, dimensions, boxes, hashes, and the resolved profile.

### Usage ledger

The ledger stores task metadata, hashes, dimensions, status, detection counts,
and compute time. It does not store image content or matched text. It does store
the manifest path, which can reveal file names and locations.

## Redaction actions

| Action | Recommendation | Reality |
|---|---|---|
| `fill` | default and recommended | draws an opaque rectangle over the box; the underlying pixels are gone in the output |
| `blur` | opt-in only | Gaussian blur can leave legible structure; not guaranteed irreversible |
| `pixelate` | opt-in only | downsample/upsample can leak shape and large text; not guaranteed irreversible |

Blur and pixelation are **not** security boundaries. Verification may flag
surviving OCR matches, but the absence of a leak does not prove the content is
unrecoverable. Use `fill` for anything sensitive.

The fill margin is a profile setting (`redaction.margin_px`, default 3 px).
Increasing it covers glyph edges that extend beyond the detected box. Very tight
boxes can leave ascenders, descenders, or italic overhangs visible; verification
may catch them as leaks.

## Verification limits

Verification re-reads the output, but it is not a proof of safety.

- **Region mode** re-OCRs only the redacted boxes. It catches failed fills, not
  detector misses.
- **Full mode** re-OCRs the whole image and re-scans faces/QR. It can catch some
  detector misses, but only if the verification OCR sees the same content.
- **MRZ** detections are not independently re-parsed by verification in 0.1.0.
- **Partial** status means an enabled detector is unimplemented. The output is
  incomplete even if verification says `verified` for the implemented entities.
- A `skipped` verification means no independent check ran.

A `verified` status means: the configured checks ran, at least one entity was
checked, and no leak was found by those checks. It does not mean the image is
provably anonymous.

## Detection limits

- OCR can miss small, low-contrast, rotated, curved, handwritten, or stylized
  text.
- Face detection misses profile views, occlusions, very small faces, and
  non-photographic representations.
- QR detection can miss damaged, mirrored, or extremely small codes.
- Barcodes, license plates, signatures, person names, addresses, and medical
  record numbers are not implemented in 0.1.0. Enabling them produces a warning
  and `partial` verification.
- Regexes are ASCII-oriented and do not cover every national ID, phone, or
  address format. `driver_license` and `national_id` are generic and noisy.
- PII in audio, video, file names, surrounding directories, or hidden layers is
  outside scope.
- Steganographic or adversarial content is outside scope.

See [Entities](entities.md) for per-entity behavior.

## Threat model

**In scope**

- A user or agent wants to share a screenshot/document without exposing visible
  text PII, faces, QR payloads, or document metadata.
- An agent needs a local, dependency-light redaction step before passing an
  artifact to another model or user.
- A team wants an auditable record of what was detected, where, and when.

**Out of scope**

- Protection against a determined adversary with the original file. Redaction
  produces a new file; the original remains sensitive.
- Legal anonymization or regulatory compliance certification.
- Recovering or proving the absence of all PII.
- Protecting secrets that are not visible in the rendered artifact.
- Preventing a downstream system from re-identifying someone through context,
  metadata correlation, or the redacted artifact's remaining content.

## Operational recommendations

1. **Keep the original** in a controlled location until the redacted artifact is
   accepted, then delete it according to policy.
2. **Use `fill`, not blur/pixelate**, for real personal data.
3. **Use `documents-strict` with full verification** for IDs, passports, and
   financial records.
4. **Check warnings and status** every time. `completed`/`partial` is not
   `verified`.
5. **Do not share manifests** unless the recipient needs the audit trail. If you
   used `--capture-text`, treat the manifest as raw PII.
6. **Manual review** is required for names, addresses, signatures, and any
   content type where a detector is marked planned.
7. **Keep dependencies current.** OCR/CV packages and model weights are part of
   the trusted computing base.
8. **Protect the ledger and manifests**; they reveal file paths and activity.
9. **Test on synthetic data** before running a batch on real documents.
10. **Do not treat a green status as a legal guarantee.** It is a signal from the
    configured checks.

## Model integrity

`bkr models download` prints the SHA-256 of the downloaded YuNet file. The
recorded hash is:

```text
8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4
```

Verify it if you operate in a high-assurance environment. OCR model weights are
installed with the `rapidocr` package; pin versions and audit your lockfile if
supply-chain integrity matters. Blinker does not verify those weights at
runtime.

## Reporting security issues

Do not open a public issue containing personal data, manifests, or original
documents. Share a minimal synthetic reproduction and the command used. See the
repository's issue tracker for the current contact path.
