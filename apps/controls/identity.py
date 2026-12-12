"""Public identity from https://ysbda.com/ and its contact page, retrieved 2026-12-12.
Symbol: https://ysbda.com/wp-content/uploads/2021/05/cropped-yemen-white-board-label-logo-1-192x192.png
"""

import base64
from functools import lru_cache
from pathlib import Path
from django.conf import settings


@lru_cache(maxsize=1)
def symbol():
    path = Path(settings.STATICFILES_DIRS[0]) / "identity" / "ysbda.png"
    return (
        "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()
        if path.is_file()
        else ""
    )


@lru_cache(maxsize=1)
def republic_symbol():
    """Public-domain reference emblem, bundled locally for marked simulations."""
    path = Path(settings.STATICFILES_DIRS[0]) / "identity" / "republic-yemen.png"
    return (
        "data:image/png;base64," + base64.b64encode(path.read_bytes()).decode()
        if path.is_file()
        else ""
    )
