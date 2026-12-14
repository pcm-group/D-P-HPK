"""Rate-Limit im Speicher (gleitendes Fenster). ponytail: gilt pro Prozess und geht bei Neustart verloren; bei mehreren Workern in die DB/Redis verlagern."""
import time
from collections import defaultdict, deque

_hits: dict[str, deque] = defaultdict(deque)


def _recent(key, window, now):
    q = _hits[key]
    while q and q[0] <= now - window:
        q.popleft()
    if not q:
        _hits.pop(key, None)
    return q


def count(key: str, window: int = 900, now: float | None = None) -> int:
    return len(_recent(key, window, now or time.monotonic()))


def hit(key: str, limit: int, window: int = 900, now: float | None = None) -> bool:
    """Zählt einen Versuch. False = Limit erreicht (der Versuch wird dann nicht mehr gezählt)."""
    now = now or time.monotonic()
    if len(_hits) > 50_000:  # Speicherschutz gegen massenhaft erfundene Schlüssel
        _hits.clear()
    q = _recent(key, window, now)
    if len(q) >= limit:
        return False
    _hits[key].append(now)
    return True


def reset(key: str):
    _hits.pop(key, None)
