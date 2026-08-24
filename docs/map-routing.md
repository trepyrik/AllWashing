# Map and routing architecture

Flutter uses `MapProviderConfig`, `RoutingProvider`, and `LocationService` boundaries. The development defaults are `flutter_map` with OpenStreetMap standard tiles and OSRM’s public demonstration router. Both public services are suitable only for development and low-volume evaluation; production must provide policy-compliant/self-hosted endpoints through `MAP_TILE_URL` and `ROUTING_BASE_URL` build defines. No private map key is committed.

The map always supports manual pan/zoom and backend browsing. Foreground location is requested only after the customer taps the location or route action. Granted permission refreshes distances around the real position. Denied, denied-forever/browser denied, disabled service, and position failure each show an explanation while retaining the map/list. No background tracking is requested.

`GET /api/v1/car-washes/nearby` accepts optional paired `lat`/`lon`, `radius`, `sort`, `access`, and `plan`. When coordinates are present, PostGIS `ST_DistanceSphere` performs radius filtering in PostgreSQL; the application does not load the full network to calculate geography in Python. The response contains coordinates, address, actual distance, minimum price, available/total station counts, current/required plan, and server-derived eligibility.

Sorting is deterministic:

- `recommended`: accessible first, then a station being available, real distance, name, stable ID;
- `nearest`: geographic distance only, with stable name/ID tie-breakers;
- `access`: eligible first;
- `price`: real configured minimum price low to high.

Filters cover all versus current-plan access, exact required tier, and radius. Physical distance is never altered by subscription status.

“Build route” calls the configured routing service, validates a non-trivial GeoJSON geometry, draws the returned polyline, and shows route distance/ETA. Failures do not draw or label a straight line as navigation. “Open in navigator” is a secondary external URI action.

OpenStreetMap attribution remains visible. A production deployment must review tile/routing capacity, acceptable-use policy, rate limits, monitoring, and an SLA before changing the environment endpoints.
