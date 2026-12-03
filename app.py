"""ASGI entry point discovered by Vercel and usable with `uvicorn app:app`."""

import sys
from pathlib import Path

# Vercel can load a source checkout without installing the project itself.
# Keep the existing src layout importable in both source and installed builds.
source_directory = str(Path(__file__).resolve().parent / "src")
if source_directory not in sys.path:
    sys.path.insert(0, source_directory)

from stockflow.main import create_app  # noqa: E402

app = create_app()
