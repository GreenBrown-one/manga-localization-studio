# Third-party software and license record

Manga Localization Studio M0-M2 does not copy source code, model weights, fonts, or datasets from
the reference projects in the roadmap. It consumes the packages below as dependencies. Users and
distributors remain responsible for following the exact license text shipped by each installed
package.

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

Optional full OCR installation (`pip install -e ".[ocr]"`), not bundled in the lightweight EXE:

| Project | Supported version | Integration / redistribution | License |
|---|---:|---|---|
| `manga-ocr` | 0.1.14-0.1.x (tested constraint 0.1.16) | Lazy Python Adapter; package installed from PyPI | Apache-2.0 |
| `kha-white/manga-ocr-base` | Upstream default | Downloaded by upstream on first use; weights are not committed or attached to releases | Apache-2.0 |
| PyTorch | Version resolved by `manga-ocr` | Optional inference runtime; not bundled in lightweight EXE | BSD-3-Clause plus bundled third-party notices |
| Hugging Face Transformers | >=4.45 resolved by `manga-ocr` | Optional model runtime | Apache-2.0 |
| fugashi / bundled MeCab | Version resolved by `manga-ocr` | Optional Japanese text normalisation dependency | MIT / BSD |
| unidic-lite / UniDic 2.1.2 | Version resolved by `manga-ocr` | Optional dictionary dependency | MIT or WTFPL / BSD |

M2 detector license decision:

| Evaluated project | License | Decision |
|---|---|---|
| `dmMaze/comic-text-detector` | GPL-3.0 | Not copied, imported, linked, bundled, or redistributed. The MIT release uses its own OpenCV Original/Clean difference Adapter. |

GitHub Actions used for CI/build are referenced as workflow actions and are not distributed in
the application binary:

| Action | Major version | License |
|---|---:|---|
| `actions/checkout` | v4 | MIT |
| `actions/setup-python` | v5 | MIT |
| `actions/upload-artifact` | v4 | MIT |

Before adding another detector/OCR, translation model, font, or dataset, update this file with the
exact version, integration mode, redistribution terms, model-card license, and commercial
restrictions.
