# Third-party software and license record

Manga Localization Studio M0/M1 does not copy source code, model weights, fonts, or datasets
from the reference projects in the roadmap. It consumes the packages below as dependencies.
Users and distributors remain responsible for following the exact license text shipped by each
installed package.

| Project | Supported version | Use | License |
|---|---:|---|---|
| Python | 3.11-3.13 | Runtime | Python Software Foundation License |
| PySide6 / Qt for Python | 6.7-6.x | Desktop GUI | LGPL-3.0-only / GPL-3.0-only / commercial options |
| OpenCV (`opencv-python`) | 4.9-4.x | Image hashing, features, RANSAC registration | Apache-2.0 |
| NumPy | 1.26-2.x | Matrix and image-array operations | BSD-3-Clause |
| Pillow | 10.2-12.x | Image metadata inspection | HPND |
| Pydantic | 2.7-2.x | Project schema validation | MIT |
| pytest | 8.2-9.x | Tests only | MIT |
| pytest-cov | 5-7.x | Test coverage only | MIT |
| Ruff | 0.8-0.x | Linting only | MIT |
| PyInstaller | 6.10-6.x | Windows packaging only | GPL-2.0-or-later with bootloader exception |

GitHub Actions used for CI/build are referenced as workflow actions and are not distributed in
the application binary:

| Action | Major version | License |
|---|---:|---|
| `actions/checkout` | v4 | MIT |
| `actions/setup-python` | v5 | MIT |
| `actions/upload-artifact` | v4 | MIT |

Before adding manga-ocr, comic-text-detector, translation models, fonts, or datasets in a later
milestone, update this file with the exact version, integration mode, redistribution terms, and
commercial restrictions.
