"""Tiny performance monitor: keeps the last few hundred request timings in memory."""
import os
import statistics
import time
from collections import deque
from datetime import datetime

STARTED_AT = datetime.utcnow()
_requests = deque(maxlen=600)          # (epoch, path, ms, status)


def record(path, ms, status):
    _requests.append((time.time(), path, ms, status))


def snapshot():
    now = time.time()
    recent = [r for r in _requests if now - r[0] <= 300]
    times = sorted(r[2] for r in recent)
    errors = sum(1 for r in recent if r[3] >= 500)
    data = {
        "uptime_seconds": int((datetime.utcnow() - STARTED_AT).total_seconds()),
        "requests_5min": len(recent),
        "avg_ms": round(statistics.mean(times), 1) if times else 0,
        "p95_ms": round(times[int(0.95 * (len(times) - 1))], 1) if times else 0,
        "error_rate": round(100 * errors / len(recent), 1) if recent else 0,
        "slowest": sorted(recent, key=lambda r: -r[2])[:5],
        "cpu": None, "memory": None,
    }
    try:
        import psutil

        proc = psutil.Process(os.getpid())
        data["memory"] = round(proc.memory_info().rss / 1_048_576, 1)
        data["cpu"] = psutil.cpu_percent(interval=None)
    except Exception:                                              # noqa: BLE001
        pass
    return data


def timeline(buckets=12, minutes=60):
    """Average response time per bucket for the admin chart."""
    now = time.time()
    span = minutes * 60 / buckets
    out = []
    for i in range(buckets):
        lo, hi = now - (buckets - i) * span, now - (buckets - i - 1) * span
        vals = [r[2] for r in _requests if lo <= r[0] < hi]
        out.append(round(sum(vals) / len(vals), 1) if vals else 0)
    return out


def format_uptime(seconds):
    d, rem = divmod(seconds, 86400)
    h, rem = divmod(rem, 3600)
    m, _ = divmod(rem, 60)
    return (f"{d}d " if d else "") + f"{h}h {m}m"
