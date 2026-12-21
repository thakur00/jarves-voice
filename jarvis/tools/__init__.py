# Importing the modules registers their tools. Each OS has its own set with the same tool names.
import sys

if sys.platform == "win32":
    from . import win_files, win_productivity, win_system, win_terminal, win_web_media  # noqa: F401
else:
    from . import files, productivity, system, terminal, web_media  # noqa: F401
from .registry import TOOLS, call, ctx, returns_data, schemas  # noqa: F401
