"""Manga Localization Studio package."""

import os
import sys

# The Windows OpenCV OpenCL runtime has emitted native access violations in
# ORB pairing on the tested stack. Honour an explicit user override.
if sys.platform == "win32":
    os.environ.setdefault("OPENCV_OPENCL_RUNTIME", "disabled")

from .models import APP_VERSION, PROJECT_SCHEMA_VERSION

__all__ = ["APP_VERSION", "PROJECT_SCHEMA_VERSION"]
__version__ = APP_VERSION
