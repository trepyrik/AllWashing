# UI/API coverage audit

This inventory was taken on `feature/app-map-subscriptions` before feature work. It is a source-level audit of every explicit action binding under `apps/mobile/lib/**` and every button, submitted form, and navigation link under `apps/web/src/**`. Repeated controls rendered from data (wash cards, plan cards, stations, tariff choices) are counted once per source declaration. Text inputs are listed with their owning submitted form or filtering action.

Baseline count: **77 interactive source declarations** (32 Flutter and 45 Vue). The large matrix below is deliberately the immutable starting-state audit: its final two columns describe the state found at the starting HEAD, not the completed state. Disabled buttons with a real precondition are considered implemented; prototype dialogs and calls to routes absent from OpenAPI are not.

| Screen | Control/button | Visible text | Current action | Expected behavior | Backend endpoint | Auth | Implemented at baseline? | Tested at baseline? |
|---|---|---|---|---|---|---|---|---|
| Flutter auth gate | Phone/code form (1) | Continue / Verify | Requests and verifies OTP | Persist tokens, load profile, resume protected flow | `POST /api/v1/auth/request-code`, `POST /api/v1/auth/verify-code`, `GET /api/v1/users/me` | Public then bearer | Partial: no refresh/profile-wide gate | Widget coverage |
| Flutter shell | Bottom destinations (1) | Home, Washes, Subscription, Profile | Changes GoRouter location | Map, List, Subscriptions, Profile navigation | Local routing | None | Partial: no Map destination | Covered indirectly |
| Flutter home | Pull to refresh (1) | Pull gesture | Invalidates health/wash providers | Refresh live health and customer wash summary | `GET /health`, `GET /api/v1/car-washes/nearby` | Mixed | Yes | No direct widget test |
| Flutter home | Subscription CTA (1) | View plans | Opens subscription prototype | Open server-backed plan catalog | `GET /api/v1/subscriptions/plans` | Bearer for entitlement | No | No |
| Flutter home | QR card (1) | Scan QR | Opens manual QR entry | Resolve QR/camera or manual token with entitlement | `GET /api/v1/qr/{token}` | Bearer | Partial: manual only, no access check | Existing QR flow test |
| Flutter home | Active session card (1) | Active wash | Opens active session | Load active session and top-up actions | `GET /api/v1/wash-sessions/active` | Bearer | Yes | Existing top-up tests |
| Flutter home | All washes CTA (1) | All washes | Opens wash list | Open live filtered list | `GET /api/v1/car-washes/nearby` | Optional/bearer enrichment | Yes, fixed location | No |
| Flutter wash list | Pull to refresh (1) | Pull gesture | Refetches fixed-coordinate nearby query | Refetch using current/manual map position and filters | `GET /api/v1/car-washes/nearby` | Optional/bearer enrichment | Partial | No |
| Flutter wash list | QR icon (1) | Scan QR | Opens manual QR entry | Open QR workflow | `GET /api/v1/qr/{token}` | Bearer | Partial | No |
| Flutter wash list | Search field (1) | Name, address or city | Local text filter | Filter returned real wash data | Local over API result | None | Yes | No |
| Flutter wash cards | Wash card (1) | Dynamic wash name/address | Opens detail by ID | Open enriched details/stations/tariff/access | `GET /api/v1/car-washes/{id}` | Optional/bearer enrichment | Partial: basic detail only | No |
| Flutter wash detail | QR action (1) | Open station QR | Opens generic manual QR | Select an actual station or resolve its QR | Detail + `GET /api/v1/qr/{token}` | Bearer | Partial | No |
| Flutter wash detail | Subscription action (1) | View subscriptions | Opens prototype plans | Open live catalog/upgrade | Subscription catalog/order APIs | Bearer | No | No |
| Flutter QR | Token submit and open (2) | Open wash | Resolves token | Resolve live QR and present station/tariff/access | `GET /api/v1/qr/{token}` | Bearer | Partial: access is not enforced | Existing repository/widget coverage |
| Flutter QR | Program cards (dynamic 1) | Dynamic program | Selects local payment amount/program | Preserve selection for reservation/payment | Reservation/payment APIs | Bearer | Yes | Existing payment flow tests |
| Flutter QR | Pay/start (1) | Continue with bank card | Opens protected payment for station | Enforce access, reserve, create hosted checkout | `POST /api/v1/stations/{id}/reservations`, `POST /api/v1/payments` | Bearer | Partial: no entitlement | Existing payment tests |
| Flutter payment | Amount chips (dynamic 1) | Dynamic amount | Selects allowed backend amount | Use server-provided allowed amount | Reservation response | Bearer | Yes | Existing widget/controller tests |
| Flutter payment | Pay (1) | Pay by bank card | Creates payment and launches hosted URL | Hosted authorization with server recovery | `POST /api/v1/payments`, `GET /api/v1/payments/{id}` | Bearer | Yes | Existing payment tests |
| Flutter payment | Retry reservation (1) | Retry | Recreates reservation | Retry same station safely | `POST /api/v1/stations/{id}/reservations` | Bearer | Yes | Existing payment tests |
| Flutter payment | Refresh status (1) | Refresh status | Polls payment | Recover status without trusting redirect | `GET /api/v1/payments/{id}` | Bearer | Yes | Existing payment tests |
| Flutter pending payment | Pending card (1) | Dynamic payment | Opens return/status screen | Resume safe polling/status | `GET /api/v1/payments/{id}` | Bearer | Yes | Existing payment tests |
| Flutter active session | Top-up chips (dynamic 1) | Dynamic amount | Selects permitted top-up | Use backend options | `GET /api/v1/wash-sessions/{id}/top-up-options` | Bearer | Yes | Existing top-up tests |
| Flutter active session | Add credit (1) | Top up | Creates hosted top-up | Authorize, equipment add-credit, capture, settle | `POST /api/v1/wash-sessions/{id}/top-ups` | Bearer | Yes | Existing top-up tests |
| Flutter active session | Refresh top-up (1) | Refresh status | Polls top-up | Recover terminal status | `GET /api/v1/wash-sessions/{id}/top-ups/{top_up_id}` | Bearer | Yes | Existing top-up tests |
| Flutter subscription | Plan cards (dynamic 1) | Start/Plus/Max | Selects hardcoded prototype | Show FREE/PLUS/MAX server catalog and entitlement | `GET /api/v1/subscriptions/plans` | Bearer | No | No |
| Flutter subscription | Continue (1) | Continue | Opens prototype notice | FREE activation or secure hosted purchase | `POST /api/v1/subscriptions/purchases` | Bearer | No | No |
| Flutter subscription | Dismiss (1) | Got it | Closes prototype sheet | Close only real feedback/status sheet | Local | None | No (prototype) | No |
| Flutter profile | QR row (1) | Scan QR | Opens QR | Open QR workflow | `GET /api/v1/qr/{token}` | Bearer | Partial | No |
| Flutter profile | Subscription row (1) | Subscription | Opens prototype plans | Open current entitlement/catalog | Subscription APIs | Bearer | No | No |
| Flutter profile | Generic setting rows (dynamic 1) | Support/legal/app | Some rows are non-actionable/null | Give each row a route/action or explanatory disabled state | Local/external as applicable | Mixed | No | No |
| Flutter load feedback | Retry (dynamic 1) | Retry | Runs supplied retry callback | Retry failed live operation | Owning endpoint | Same as owner | Yes | Existing widget tests |
| Vue login | Credential form (1) | Log in | Calls nonexistent username/password route with defaults | Two-step phone OTP and role check | Auth OTP endpoints + `/users/me` | Public then bearer | No | No |
| Vue login | Show-password checkbox (1) | Show password | Toggles password visibility | Removed when OTP UI lands | Local | None | No (obsolete) | No |
| Vue owner layout | Brand/nav links (4) | Overview, Management, Payments | Router navigation | Navigate only to authorized real views | Local, views call owner/admin APIs | Bearer/role | Partial | Router build only |
| Vue owner layout | Logout (1) | Log out | Calls logout then clears storage | Revoke/close session and clear tokens | `POST /api/v1/auth/logout` | Bearer | Partial: backend is currently no-op | No |
| Vue dashboard | Management links (3) | Manage/Open/Go | Opens objects view | Open live owner objects | Owner GET APIs | Owner/platform | No: GET routes absent | No |
| Vue dashboard | Refresh (1) | Refresh | Refetches dashboard/washes | Refetch authorized live summary | Owner GET APIs | Owner/platform | No: GET routes absent | No |
| Vue objects | Add company/wash (2) | Add company / Add wash | Opens forms | Open authorized form | Local; submits owner APIs | Owner/platform | Partial | No |
| Vue objects | Close/cancel form (5) | Close/Cancel | Closes modal | Discard unsaved local form | Local | Owner/platform | Yes | No |
| Vue objects | Create company (1) | Create company | POST exists | Create in authorized scope and refresh | `POST /api/v1/owner/companies` | Owner/platform | Partial: tenant enforcement incomplete | No |
| Vue objects | Create wash (1) | Create wash | POST exists | Create in authorized company scope and refresh | `POST /api/v1/owner/car-washes` | Owner/platform | Partial | No |
| Vue objects | Add station (2 entry points, 1 submit) | + Station / Create station | POST exists | Create in authorized wash | `POST /api/v1/owner/car-washes/{id}/stations` | Owner/platform | Partial | No |
| Vue objects | Publish tariff (2 entry points, 1 submit) | New tariff / Publish tariff | POST exists | Publish in authorized wash | `POST /api/v1/owner/car-washes/{id}/tariffs` | Owner/platform | Partial | No |
| Vue objects | Empty-state actions (2) | Create company / Add wash | Opens forms | Same real create flows | Owner APIs | Owner/platform | Partial | No |
| Vue objects | Retry (1) | Retry | Calls query refetch | Retry authorized GET | `GET /api/v1/owner/car-washes` | Owner/platform | No: route absent | No |
| Vue objects | Issue/copy QR (2) | QR / Copy | Issues real QR then copies URL | Authorized QR issue and clipboard feedback | `POST /api/v1/owner/stations/{id}/qr` | Owner/platform | Partial | No |
| Vue payment status | Search form (1) | Find | Reads payment and refunds | Read safe diagnostics/status by ID | Payment/refund GET APIs | Platform admin | Yes | API unit tests |
| Vue payment return | Close (1) | Close page | Calls `window.close` | Close provider return tab; otherwise show instruction | Local | None | Yes | No |
| Vue client QR | Brand/demo/error navigation (3) | Brand, demo, retry | Navigates/refetches | Live QR should refetch; demo explicitly identified | `GET /api/v1/qr/{token}` | Public/bearer enrichment | Partial | No |
| Vue client QR | Program cards (dynamic 1) | Dynamic program | Selects local prototype | Either connect customer payment or clearly mark preview-only | Reservation/payment APIs | Bearer | No (prototype) | No |
| Vue client QR | Start CTA (1) | Start washing | Opens prototype modal | This owner web is not customer checkout; disable with explicit mobile-app handoff | None by product boundary | None | No | No |
| Vue client QR | Modal close controls (3) | Close / Return | Close prototype dialog | Close explanatory handoff only | Local | None | Partial | No |
| New Flutter map | Marker, details, route, navigator, filters/sorts (0 baseline) | Not present | Not present | Interactive map, real route geometry and access-aware actions | Nearby/detail/subscription APIs + routing provider | Mixed | No | No |
| New Vue subscription admin | Catalog, pricing, activation, assignments (0 baseline) | Not present | Not present | Platform-only management | Admin subscription APIs | Platform admin | No | No |

## Starting gaps

- The Vue owner client calls three GET endpoints that do not exist in the inspected FastAPI OpenAPI document: `/api/v1/owner/dashboard`, `/api/v1/owner/companies`, and `/api/v1/owner/car-washes`.
- Vue login calls nonexistent `/api/v1/auth/login` and ships visible demo username/password defaults. The backend actually exposes phone OTP.
- Flutter subscriptions and the Vue customer QR start action are explicitly prototypes.
- Flutter nearby data uses fixed Minsk coordinates; there is no map, permission workflow, route provider, or access filtering.
- Backend reservation and QR resolution do not yet enforce subscription entitlement.
- The backend logout route currently returns success without session revocation, and neither frontend performs refresh-token recovery.

## Final reconciliation

The completed source contains **89 explicit interactive action declarations** by the final static scan (47 Flutter action bindings and 42 Vue form/button/link declarations). Repeated controls generated from washes, stations, plans, filters, and assignments remain grouped as one declaration. The new declarations are primarily the map actions/filters, live subscription purchase/recovery, and platform subscription administration.

| Final area | Real behavior/API | Auth/enforcement | Automated evidence | Final status |
|---|---|---|---|---|
| Flutter OTP, restart, refresh, logout, 401 | OTP APIs, secure token storage, one refresh/retry, server revocation | Public OTP then bearer | Backend refresh rotation/revocation integration test; Flutter analysis/build | Implemented |
| Flutter map markers and selection | Live `/api/v1/car-washes/nearby` DTOs | Optional identity enriches entitlement | Marker/locked and accessible PLUS widget tests | Implemented |
| Location and manual browsing | Foreground-only geolocation; all denial states retain map/list | Device/browser permission | Granted and denied widget tests | Implemented |
| Internal route and external navigator | Provider route geometry/polyline plus Google Maps URI | No backend auth | Route success and failure widget tests | Implemented |
| Map sort/filter/radius/plan | Server query parameters; no client distance manipulation | Optional bearer | Widget parameter test and PostGIS integration tests | Implemented |
| Wash detail and station selection | Live detail/stations, reservation, payment, status recovery | Bearer; entitlement checked server-side | Existing payment suite plus entitlement bypass tests | Implemented |
| QR workflow | Manual token entry is retained and explicitly explained; live QR resolve and payment handoff | Bearer; entitlement checked server-side | Backend QR bypass test and existing Flutter coverage | Implemented (camera scanning intentionally unavailable) |
| Hosted wash payment and top-up | Existing secure APIs and shared checkout launcher, including relative local fake URLs | Bearer, idempotency, signed webhooks | Existing Flutter/backend payment and top-up suites | Implemented |
| Profile | Live `/api/v1/users/me`, real role/phone, logout | Bearer | Auth/backend integration and client build | Implemented |
| Subscription catalog/current plan | Live catalog/current entitlement | Optional catalog, bearer current plan | Backend catalog/domain tests and Flutter widget tests | Implemented |
| Subscription purchase/recovery | Plan ID only, stable idempotency, hosted checkout, backend polling | Bearer; price/provider server-owned | Backend purchase/activation/failure tests and Flutter checkout/poll/failure tests | Implemented |
| Vue OTP and logout | Backend OTP, profile role check, refresh rotation, logout revocation | Owner/platform routing | Backend auth test; Vue typecheck/build | Implemented |
| Vue owner dashboard/objects | Real tenant-scoped GET and mutation APIs | Owner membership or platform role | Backend regression suite; Vue build | Implemented |
| Vue subscription administration | Plans, price/account/status, configurable wash assignments | Platform admin only | Authorized/unauthorized backend tests and API unit tests | Implemented |
| Vue customer QR page | Live preview with explicit customer-app handoff; prototype payment removed | Public preview | Vue build | Implemented product boundary |

There are **zero silent/no-op visible controls** remaining. Controls disabled during loading, for current plans, or for missing server configuration communicate their precondition. External navigation, provider-hosted checkout, clipboard access, and a real bePaid sandbox transaction still require manual browser/provider acceptance; their local application paths are implemented.
