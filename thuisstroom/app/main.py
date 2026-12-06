"""Start de server:  python -m app.main"""

from __future__ import annotations

import logging
import os

import uvicorn

from app.api import create_app
from app.config import Settings


def main() -> None:
    logging.basicConfig(
        level=os.environ.get("TS_LOG_LEVEL", "INFO").upper(),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    settings = Settings.from_env()
    uvicorn.run(create_app(settings), host=settings.host, port=settings.port, log_level="info")


if __name__ == "__main__":
    main()
