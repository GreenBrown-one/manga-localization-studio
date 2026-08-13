# Security and privacy

## Privacy boundary

M0/M1 is local-first. It does not contain analytics, telemetry, upload code, cloud APIs, OCR, or
translation services. Image paths and registration matrices are stored only in the user's
`project.json` and local application log.

## Reporting a vulnerability

Please open a GitHub security advisory instead of a public issue when a vulnerability could
expose local files or execute untrusted project data. Do not include private manga pages in a
report; use a synthetic reproduction.

Project files are validated, but users should still treat projects and images from untrusted
sources as untrusted input and keep dependencies updated.
