from __future__ import annotations

from slowapi import Limiter
from slowapi.util import get_remote_address

# Single shared limiter for the app (fastapi + slowapi requires one instance).
limiter = Limiter(key_func=get_remote_address)
