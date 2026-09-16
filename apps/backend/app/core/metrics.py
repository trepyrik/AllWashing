from collections import Counter
from threading import Lock
from time import monotonic


def _escape_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace('"', '\\"')


class MetricsRegistry:
    """Small dependency-free metrics registry for internal staging visibility."""

    def __init__(self) -> None:
        self._lock = Lock()
        self._counters: Counter[tuple[str, tuple[tuple[str, str], ...]]] = Counter()
        self._latency_total_seconds = 0.0
        self._request_count = 0
        self._started_at = monotonic()

    def increment(self, name: str, **labels: str) -> None:
        key = (name, tuple(sorted((key, value) for key, value in labels.items())))
        with self._lock:
            self._counters[key] += 1

    def observe_request(self, *, route: str, status_code: int, duration_seconds: float) -> None:
        self.increment(
            "allwashing_http_requests_total",
            route=route,
            status=str(status_code),
        )
        with self._lock:
            self._request_count += 1
            self._latency_total_seconds += duration_seconds
        if status_code >= 500:
            self.increment("allwashing_http_errors_total", class_="5xx")

    def render_prometheus(self) -> str:
        with self._lock:
            counters = list(self._counters.items())
            request_count = self._request_count
            latency_total = self._latency_total_seconds
        lines = [
            "# HELP allwashing_process_uptime_seconds Process uptime.",
            "# TYPE allwashing_process_uptime_seconds gauge",
            f"allwashing_process_uptime_seconds {monotonic() - self._started_at:.3f}",
            "# HELP allwashing_http_request_duration_seconds_sum HTTP request duration sum.",
            "# TYPE allwashing_http_request_duration_seconds_sum counter",
            f"allwashing_http_request_duration_seconds_sum {latency_total:.6f}",
            "# HELP allwashing_http_requests_observed_total Requests observed by the middleware.",
            "# TYPE allwashing_http_requests_observed_total counter",
            f"allwashing_http_requests_observed_total {request_count}",
        ]
        for (name, labels), value in sorted(counters):
            rendered_labels = ""
            if labels:
                rendered_labels = (
                    "{" + ",".join(f'{key}="{_escape_label(value)}"' for key, value in labels) + "}"
                )
            lines.append(f"{name}{rendered_labels} {value}")
        return "\n".join(lines) + "\n"


metrics = MetricsRegistry()
