import logging
import os
import sys

LOG_LEVEL = os.environ.get("LOG_LEVEL", "INFO").upper()

# Console logger for containerized environments (Render, Docker, etc.)
logger = logging.getLogger("bot")
logger.setLevel(LOG_LEVEL)
logger.propagate = False

if not logger.handlers:
    handler = logging.StreamHandler(stream=sys.stdout)
    formatter = logging.Formatter(
        "[%(asctime)s][%(levelname)s] %(name)s: %(message)s",
        "%Y-%m-%d %H:%M:%S",
    )
    handler.setFormatter(formatter)
    logger.addHandler(handler)

# Also tune the root logger so discord.py emits to stdout.
logging.basicConfig(
    level=LOG_LEVEL,
    handlers=logger.handlers,
    format="[%(asctime)s][%(levelname)s] %(name)s: %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
