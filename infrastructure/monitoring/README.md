# Monitoring

Staging emits structured JSON logs to stdout/stderr and exposes an internal, token-protected
`/metrics` endpoint with request counts, status classes, latency sum, and process uptime. Keep
metrics on the private network and collect them with the platform of choice; no paid vendor is
required. Recommended alerts are documented in `docs/staging.md`.
