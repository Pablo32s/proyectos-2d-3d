"""studio-3d-pro entrypoint: FastAPI app mounting the read-only Free submodule + Pro game-ready layer.

Run locally from the Pro repo root (the Free runtime venv already has every dependency):

    ~/Hunyuan3D-2/venv/bin/python -m uvicorn app_pro:app --host 127.0.0.1 --port 8750

or simply:

    ~/Hunyuan3D-2/venv/bin/python app_pro.py
"""

from __future__ import annotations

import os

from pro_studio.api.app_factory import create_pro_app

app = create_pro_app()


if __name__ == "__main__":
    import time
    import uvicorn

    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    os.environ.setdefault("PRO_CACHE_BUST", str(int(time.time() * 1000)))
    host = os.environ.get("PRO_HOST", "127.0.0.1")
    port = int(os.environ.get("PRO_PORT", "8750"))
    uvicorn.run(app, host=host, port=port, log_level="info")
