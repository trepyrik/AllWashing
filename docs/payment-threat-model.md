# Payment threat model

## Scope and security objective

This threat model covers the sandbox payment backend through Task 8A. It does not assert production readiness or PCI DSS compliance. Its objective is to prevent untrusted input, concurrency, crashes, or inconsistent state from manufacturing an irreversible financial or equipment outcome.

External clients, redirects, webhook requests, equipment networks, provider networks, and worker processes are untrusted or unreliable. Provider-account bindings, signed webhook contents, provider transaction identifiers, equipment execution results, and reconciliation candidates become trusted only after their explicit checks succeed.

## Assets and trust boundaries

Protected assets are customer and merchant funds, authorizations, captures, refunds, merchant credentials, webhook trust, equipment-start authority, RequestIDs, and audit records.

```text
Mobile/browser -> AllWashing API -> PostgreSQL / Redis
                           |
                           +-> settlement/reconciliation worker -> bePaid API
                           |
                           +-> wash gateway/controller

bePaid webhook -> authenticated and signature-verified webhook boundary -> payment domain
```

PostgreSQL is authoritative, but processors validate immutable bindings because historical or test-injected records may be inconsistent. Redis is a dependency, not financial truth. The hosted checkout and bePaid API are external trust boundaries. The wash gateway can report executed, definitely not executed, retryable non-execution, or unknown execution.

## STRIDE analysis

| Threat | Asset | Control | Residual risk | Automated coverage |
| --- | --- | --- | --- | --- |
| Forged mobile financial fields | Payment identity and state | Public Pydantic schemas forbid extra fields; provider/account/currency/status are server-owned | Compromised application server remains out of scope | `test_mobile_payment_schema_rejects_server_owned_financial_identity`, `test_openapi_has_no_writable_provider_financial_identity` |
| Spoofed webhook | Authorization and equipment-start authority | HTTP Basic account authentication, RSA signature over exact bytes, sandbox/account/amount/currency/type checks | Private-key or merchant-secret compromise requires credential rotation | `test_invalid_basic_or_signature_never_authorizes`, `test_duplicate_webhook_authentication_headers_fail_closed` |
| Webhook replay or semantic duplicate | Equipment and authorization | Provider-event uniqueness, payment row lock, idempotent session/command creation | Provider can emit materially different legitimate events | `test_one_hundred_signed_webhook_replays_have_one_business_effect`, `test_semantic_duplicate_with_different_bytes_has_one_business_effect` |
| Webhook resource exhaustion | API availability | Content type/declared length validation and bounded streaming read | Distributed volumetric attacks require infrastructure controls | `test_webhook_streaming_limit_stops_before_consuming_remaining_body`, `test_bepaid_webhook_endpoint_rejects_content_type_and_declared_size` |
| Cross-tenant merchant substitution | Merchant funds and credentials | Immutable payment account/company/merchant binding; no default fallback after creation | Operator may intentionally configure the wrong account before payment creation | `test_authenticated_cross_account_webhook_moves_payment_to_manual_review`, `test_operation_rejects_changed_merchant_or_production_account` |
| Default-account switch after payment | Merchant routing | Operations retain `PaymentTransaction.provider_account_id` | Disabled original account requires manual intervention | `test_payment_binding_is_immutable_and_survives_default_change`, `test_refund_keeps_original_account_when_company_default_changes` |
| Duplicate reservation/payment | Equipment exclusivity and funds | Station row locks, reservation ownership, reservation uniqueness, user-scoped idempotency | Database outage prevents new work | `test_fifty_competing_reservations_leave_at_most_one_active`, `test_twenty_concurrent_identical_payment_requests_create_one_authorization` |
| CAPTURE/VOID race | Customer funds | Domain state validation and partial unique financial-direction index | Direct privileged database tampering remains detectable, not self-healing | `test_concurrent_capture_and_void_cannot_both_proceed`, `test_capture_void_constraint_and_request_id_uniqueness_fail_closed` |
| Duplicate worker execution | Funds | `FOR UPDATE SKIP LOCKED`, lease/claim tokens, immutable RequestID, provider idempotency | Provider idempotency is time-bounded | `test_expired_settlement_lease_rejects_stale_worker_finalize`, `test_request_id_safety_window_boundary_never_replaces_identity` |
| Provider response loss | Funds and local state | UNKNOWN outcome, same RequestID within safety window, GET-only strict reconciliation | Not-found cannot prove absence; horizon exhaustion requires review | `test_crash_after_provider_success_recovers_lease_with_immutable_request`, `test_refund_response_loss_recovers_by_get_without_second_post` |
| Malicious reconciliation result ordering | Funds | Inspect every candidate and require exactly one strict match | Provider corruption can force manual review | `test_tracking_lookup_filters_all_results_and_never_uses_first`, `test_two_strict_tracking_matches_are_ambiguous`, `test_reconciliation_is_provider_read_only` |
| Refund overrun or duplicate | Customer/merchant funds | Full-refund eligibility, capture parent binding, unique active workflow, unique refund operation, amount summation | Partial refunds are deliberately unsupported | `test_two_concurrent_admins_create_at_most_one_refund`, `test_missing_capture_uid_or_over_refund_blocks_provider_submission` |
| Refund cancellation after submission | Refund truth | Operation-first lock and cancellation cutoff once claimed | A race can leave the refund pending rather than cancelled, by design | `test_refund_cancellation_and_worker_claim_are_mutually_exclusive` |
| Unknown equipment execution | Equipment and funds | No CAPTURE or VOID guess; payment/session enter review | Human/provider/controller investigation is required | `test_retryable_and_unknown_equipment_results_do_not_guess_settlement` |
| Secret or card-data disclosure | Credentials and customer data | Secret types excluded from repr/serialization, recursive logging redaction, sanitized webhook persistence | External observability systems require their own access controls | `test_secret_canaries_never_reach_api_logs_audit_or_repr`, `test_card_and_browser_data_are_not_retained_after_verified_webhook` |
| Log injection | Audit integrity | Structured JSON logging and control-character rejection in support text | Unicode presentation attacks remain an operator-interface concern | `test_refund_support_text_cannot_inject_structured_log_events` |
| Production misconfiguration | Funds and credentials | Production rejects fake/sandbox modes, HTTP callbacks, and missing verification material | Production bePaid execution is not implemented | `test_bepaid_production_combinations_fail_closed`, `test_readiness_is_read_only_and_secret_free` |

## Residual risks

- Production bePaid execution and production credential acceptance are intentionally unavailable.
- Full boundary-by-boundary process-kill testing inside PostgreSQL commit internals is not automated; durable enqueue, post-claim recovery, provider-response loss, stale finalization, and reconciliation recovery are covered.
- Provider tracking fallback for refunds depends on provider status results exposing the retained operation tracking identity.
- Volumetric DDoS protection, host compromise, database-superuser compromise, and external observability access controls belong to deployment security and are not proven here.
- Manual review is deliberately fail-safe but depends on an audited operational response.
