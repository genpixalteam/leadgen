"""Unified structured logging for D:\\leadgen (rotating file + console + PostgreSQL app_logs)."""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parents[2]
LOG_PATH = ROOT_DIR / "data" / "server.log"

_CONFIGURED = False


def get_logger(name: str = "leadgen") -> logging.Logger:
    global _CONFIGURED
    if not _CONFIGURED:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        root_lg = logging.getLogger("leadgen")
        root_lg.setLevel(logging.INFO)
        if not root_lg.handlers:
            fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
            fh = RotatingFileHandler(LOG_PATH, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8")
            fh.setFormatter(fmt)
            sh = logging.StreamHandler(sys.stderr)
            sh.setFormatter(fmt)
            root_lg.addHandler(fh)
            root_lg.addHandler(sh)
        root_lg.propagate = False
        _CONFIGURED = True
    return logging.getLogger(name)


def log_event(
    module: str,
    action: str,
    message: str,
    *,
    level: str = "INFO",
    recipient: str = "",
    business: str = "",
    status: str = "",
    details: dict[str, Any] | None = None,
    persist_db: bool = True,
) -> None:
    """Log to rotating server.log/console and optionally persist into app_logs."""
    lg = get_logger(f"leadgen.{module}")
    lvl = str(level or "INFO").upper()
    ctx_parts = [f"[{module}:{action}]"]
    if recipient:
        ctx_parts.append(f"to={recipient}")
    if business:
        ctx_parts.append(f"biz={business}")
    if status:
        ctx_parts.append(f"status={status}")
    line = f"{' '.join(ctx_parts)} {message}"
    if lvl == "ERROR":
        lg.error(line)
    elif lvl in ("WARN", "WARNING"):
        lg.warning(line)
    else:
        lg.info(line)

    if persist_db and "unittest" not in sys.modules:
        try:
            from backend.storage import lead_store

            lead_store.add_app_log(
                level=lvl,
                module=module,
                action=action,
                message=message,
                recipient=recipient,
                business=business,
                status=status,
                details=details,
            )
        except Exception:
            pass
