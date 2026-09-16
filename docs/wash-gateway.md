# Wash gateway operations

AllWashing keeps the existing payment flow unchanged:

`authorized payment -> durable equipment command -> CONFIRMED equipment result -> capture`.

The private gateway service exposes only the authenticated `POST /internal/v1/commands`
endpoint. It accepts the fixed operations `START_SESSION` and `ADD_CREDIT`; arbitrary
controller commands are not part of the contract.

## Command contract

Every request contains `command_id`, `request_id`, `station_id`, `operation`,
`created_at`, and an operation-specific `parameters` object. The backend builds this
payload from server-owned session, station, tariff, and amount data. The gateway
resolves `station_id` through `GATEWAY_STATION_MAP` to a controller channel.

Gateway results are `PENDING`, `CONFIRMED`, `FAILED`, or `UNKNOWN`. `CONFIRMED` means
the controller confirmed the physical effect. `FAILED` means it definitely did not
execute. A timeout, lost response, or gateway restart during processing is `UNKNOWN`;
it is never converted to success, failure, capture, or a blind retry. The backend's
existing reconciliation/manual-review path handles ambiguity.

The gateway persists a command ledger in `GATEWAY_DATABASE_PATH`. A repeated command
ID or request ID replays the stored result. A command left `PROCESSING` after restart
returns `UNKNOWN`, preventing a second physical action.

## Local development

Local `run-local.cmd` defaults to `BACKEND_EQUIPMENT_PROVIDER=fake` and the existing
fake worker. The gateway's `FakeControllerAdapter` is deterministic and supports
`success`, `definitive_failure`, `unknown`, and `delayed_success` through
`GATEWAY_FAKE_CONTROLLER_SCENARIO`. This control is for development/tests only.

To exercise the authenticated gateway path, configure `BACKEND_EQUIPMENT_PROVIDER=gateway`,
set the same `BACKEND_EQUIPMENT_GATEWAY_AUTH_TOKEN` and `GATEWAY_AUTH_TOKEN`, and add
an explicit JSON mapping such as:

```text
GATEWAY_STATION_MAP={"<station UUID>":"controller-channel-1"}
```

The default empty mapping fails clearly with `station_mapping_missing`.

## Heartbeat and troubleshooting

The gateway probes its controller adapter on the configured heartbeat interval and
reports the station mapping to the authenticated backend heartbeat endpoint. The
backend stores `last_seen_at` and exposes `ONLINE`, `OFFLINE`, and `UNKNOWN` separately
from the station's configured `AVAILABLE`, `BUSY`, or `DISABLED` state. An old heartbeat
is treated as `OFFLINE` after `BACKEND_EQUIPMENT_HEARTBEAT_TIMEOUT_SECONDS`.

Owner/Admin `/owner/equipment` and `/admin/owner/equipment` are read-only operational
views for mappings, heartbeat, and the last command/result. They never expose tokens
or provide raw hardware control.

Production must use a concrete controller adapter and private network/VPN or TLS
between backend and gateway. Do not commit controller addresses, passwords, or
service tokens. A physical controller smoke test is manual and is not implied by
the fake-controller acceptance suite.
