"""Compatibility shim for settings_store.py -> backend.storage.settings_store."""
import sys
from pathlib import Path
_root = str(Path(__file__).resolve().parent)
if _root not in sys.path:
    sys.path.insert(0, _root)
from backend.storage import settings_store as _impl
if __name__ == "__main__" and hasattr(_impl, "main"):
    raise SystemExit(_impl.main())
sys.modules[__name__] = _impl
