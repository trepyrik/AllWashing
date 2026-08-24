# Subscription model

AllWashing exposes three server-owned fixed-period tiers. A new or expired user has an effective `FREE` entitlement without a payment row. `PLUS` includes every wash assigned to `FREE` plus washes assigned to `PLUS`. `MAX` has `includes_all_washes=true` and includes every active public wash. A wash explicitly assigned to `MAX`, or a newly created wash awaiting configuration, requires MAX.

The business configures `SubscriptionPlanCarWash` rows; no location name, district, or “city center” rule is encoded in source. Existing washes are assigned to FREE once by migration `0013` so introducing enforcement does not unexpectedly revoke established access. Newly created washes must be classified by a platform administrator.

`SubscriptionPlan` owns price, currency, duration, active state, ordering, all-wash behavior, and the safe payment-provider-account reference. `UserSubscription` owns server timestamps and the payment link. `SubscriptionOrder` snapshots plan price, currency, duration, request hash, and stable user idempotency key. Device time and client-submitted price are never authoritative.

Paid purchases use `SUBSCRIPTION_PURCHASE`: hosted authorization → trusted signed webhook → durable CAPTURE → `PAID` → activation. They never create an equipment command. Duplicate submissions with the same logical key return the same order/payment. A failed, cancelled, or manual-review payment does not activate access. Expiration falls back to FREE based on backend time. Automatic renewal and stored-card billing are not implemented.

Reservation creation and QR resolution call the same entitlement service. Locked markers and upgrade prompts are presentation only; direct API calls still receive a structured 403.

Platform administrators manage plans at `/owner/subscriptions`. OWNER users cannot call `/api/v1/admin/subscriptions/**`. FREE remains price zero, MAX remains all-washes, and MAX’s exhaustive relationship is not editable.

The manual development seed is additive:

```powershell
docker compose exec -T backend python -m scripts.seed_demo
```

It creates only clearly fictional Minsk demonstrations for FREE, PLUS, and MAX, configures fake sandbox checkout only when the paid catalog is still unconfigured, and never overwrites an existing row.
