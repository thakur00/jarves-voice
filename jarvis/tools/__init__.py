# Importing the modules registers their tools.
from . import files, productivity, system, terminal, web_media  # noqa: F401
from .registry import TOOLS, call, ctx, returns_data, schemas  # noqa: F401
