# Security and privacy

## Privacy boundary

M0-M2 is local-first. It does not contain analytics, telemetry, image-upload code, cloud APIs, or
translation services. Image paths, registration matrices, region masks and OCR text stay in the
user's project directory and local application log.

The optional Manga OCR Adapter runs locally. Its upstream package downloads model files from
Hugging Face on first use; it does not send manga image crops to an inference API. Users in a
controlled environment should prefetch/audit that model cache according to their own supply-chain
policy or use manual entry.

## Reporting a vulnerability

Please open a GitHub security advisory instead of a public issue when a vulnerability could
expose local files or execute untrusted project data. Do not include private manga pages in a
report; use a synthetic reproduction.

Project files are schema-validated, but users should still treat projects, images, model caches and
Adapter packages from untrusted sources as untrusted input and keep dependencies updated.
