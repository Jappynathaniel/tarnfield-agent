"""stubs/app.py shares the package name `app`, so load it by path."""
import importlib.util
from pathlib import Path

_spec = importlib.util.spec_from_file_location("stubs_server", Path(__file__).parents[2] / "stubs" / "app.py")
_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_module)
stubs_app = _module.app
