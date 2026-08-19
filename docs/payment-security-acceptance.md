# Payment security acceptance

This checklist records automated evidence for the sandbox backend as of Task 8A. `PASS` means the named deterministic tests ran successfully. `DEFERRED` means the control is intentionally outside current automated acceptance. It does not claim production readiness or PCI DSS compliance.

## Critical acceptance matrix

| Status | Invariant or attack | Automated evidence |
| --- | --- | --- |
| PASS | Integer-minor-unit money conservation and full-refund constraint | `test_money_conservation_accepts_only_minor_unit_full_refund_states`, `test_money_conservation_rejects_impossible_financial_facts` |
| PASS | Irreversible PAID/CANCELLED/REFUNDED facts require successful provider evidence | `test_irreversible_payment_states_require_trusted_external_evidence`, `test_operation_requires_trusted_authorization_uid_and_correct_business_state` |
| PASS | Forged client fields cannot set provider identity or financial state | `test_mobile_payment_schema_rejects_server_owned_financial_identity`, `test_refund_schema_rejects_caller_owned_financial_overrides` |
| PASS | Public OpenAPI has no writable provider/account/UID/status fields | `test_openapi_has_no_writable_provider_financial_identity` |
| PASS | Blank, whitespace, confusable, oversized, and noncanonical idempotency headers are rejected | `test_idempotency_header_rejects_blank_confusable_and_noncanonical_values` |
| PASS | Concurrent identical payment submission creates one payment and hosted authorization | `test_twenty_concurrent_identical_payment_requests_create_one_authorization`, `test_duplicate_bepaid_payment_request_creates_one_hosted_checkout` |
| PASS | Fifty station reservation contenders leave one active reservation | `test_fifty_competing_reservations_leave_at_most_one_active` |
| PASS | One user cannot consume another user's reservation | `test_expired_reservation_and_payment_idempotency_rules`, `test_two_users_cannot_reserve_same_station` |
| PASS | Forged or malformed webhook cannot authorize or start equipment | `test_invalid_basic_or_signature_never_authorizes`, `test_unverified_webhook_cannot_start_equipment`, `test_signed_malformed_or_unexpected_json_is_rejected_after_verification` |
| PASS | Duplicate webhook authentication headers fail closed | `test_duplicate_webhook_authentication_headers_fail_closed` |
| PASS | Webhook body is bounded without trusting Content-Length | `test_webhook_streaming_limit_stops_before_consuming_remaining_body`, `test_bepaid_webhook_endpoint_rejects_content_type_and_declared_size` |
| PASS | One hundred concurrent signed webhook replays create one event/session/start command | `test_one_hundred_signed_webhook_replays_have_one_business_effect` |
| PASS | Semantically duplicate signed events create one business effect | `test_semantic_duplicate_with_different_bytes_has_one_business_effect` |
| PASS | Amount, currency, test flag, tracking, type, merchant, and UID mismatch never start equipment | `test_signed_identity_mismatch_moves_to_manual_review`, `test_non_successful_or_unmatched_notification_never_starts_equipment`, `test_bound_provider_transaction_uid_cannot_change` |
| PASS | Cross-account/tenant webhook and operation routing fail closed | `test_authenticated_cross_account_webhook_moves_payment_to_manual_review`, `test_operation_rejects_changed_merchant_or_production_account`, `test_cross_company_car_wash_assignment_is_rejected` |
| PASS | Merchant default changes cannot reroute webhook, capture, reconciliation, or refund | `test_payment_binding_is_immutable_and_survives_default_change`, `test_refund_keeps_original_account_when_company_default_changes` |
| PASS | Disabled original account prevents settlement and does not fall back | `test_operation_rejects_inactive_bound_account` |
| PASS | Browser/deep-link success flags cannot manufacture PAID | `test_redirect_success_cannot_mark_payment_paid` |
| PASS | UNKNOWN equipment never becomes CAPTURE or VOID guess | `test_retryable_and_unknown_equipment_results_do_not_guess_settlement` |
| PASS | Controller replay/ALREADY_EXECUTED produces one logical start and CAPTURE | `test_already_executed_enqueues_one_capture_and_duplicate_processing_is_safe` |
| PASS | CAPTURE and VOID cannot coexist for one authorization | `test_concurrent_capture_and_void_cannot_both_proceed`, `test_capture_void_constraint_and_request_id_uniqueness_fail_closed` |
| PASS | Multiple financial workers have one active claim | `test_concurrent_capture_reuses_one_operation_and_request_id`, `test_ten_refund_replays_and_two_workers_keep_one_financial_operation` |
| PASS | Expired CAPTURE/VOID/REFUND leases reject stale worker finalization | `test_expired_settlement_lease_rejects_stale_worker_finalize` |
| PASS | Expired reconciliation lease rejects stale query finalization | `test_expired_reconciliation_lease_rejects_stale_query_finalize` |
| PASS | RequestIDs are unique, immutable, operation-specific, and retained across restarts | `test_provider_operation_request_ids_are_stable_and_disjoint`, `test_unknown_operation_survives_restart_and_retries_same_request_id` |
| PASS | Just-inside safety horizon may retry; just-outside blocks POST and schedules reconciliation | `test_request_id_safety_window_boundary_never_replaces_identity`, `test_unsafe_or_exhausted_settlement_is_not_resent` |
| PASS | Ambiguous provider responses never become success | `test_financial_timeout_is_unknown_and_retries_same_request_id`, `test_refund_timeout_is_unknown_and_reuses_request_id`, `test_malformed_financial_response_is_unknown` |
| PASS | Reconciliation requires exactly one strict result and never selects first | `test_tracking_lookup_filters_all_results_and_never_uses_first`, `test_zero_strict_tracking_matches_stays_unresolved`, `test_two_strict_tracking_matches_are_ambiguous` |
| PASS | Reconciliation is provider read-only for CAPTURE, VOID, and REFUND | `test_reconciliation_is_provider_read_only`, `test_recovery_uses_only_get_and_persists_provider_uid` |
| PASS | Refund roles are explicit: client/owner/manager/support denied; platform/super admin allowed | `test_refund_endpoint_rbac_matrix` |
| PASS | Concurrent refunds cannot over-refund | `test_two_concurrent_admins_create_at_most_one_refund`, `test_missing_capture_uid_or_over_refund_blocks_provider_submission` |
| PASS | Refund cancellation and worker claim are mutually exclusive | `test_refund_cancellation_and_worker_claim_are_mutually_exclusive` |
| PASS | Unrelated MANUAL_REVIEW reasons cannot be auto-repaired | `test_unrelated_manual_review_cannot_be_auto_repaired`, `test_cancellation_cannot_reverse_unrelated_manual_review` |
| PASS | Corrupt bindings stop provider traffic | `test_corrupt_local_binding_never_queries_provider`, `test_missing_capture_uid_or_over_refund_blocks_provider_submission` |
| PASS | Provider UID collisions and CAPTURE/VOID direction are database constrained | `test_persisted_provider_operation_uid_is_immutable`, `test_capture_void_constraint_and_request_id_uniqueness_fail_closed` |
| PASS | Canary secrets stay out of public response, logs, audit, and repr | `test_secret_canaries_never_reach_api_logs_audit_or_repr`, `test_resolved_credentials_do_not_repr_serialize_log_or_leak_in_errors` |
| PASS | PAN/CVV/BIN/holder/token/billing/email/browser payload data is not retained | `test_card_and_browser_data_are_not_retained_after_verified_webhook`, `test_checkout_status_is_normalized_without_retaining_card_data` |
| PASS | Support/refund text cannot inject structured log events | `test_refund_support_text_cannot_inject_structured_log_events` |
| PASS | Production fake/sandbox/missing/HTTP configuration fails closed | `test_fake_payment_provider_is_rejected_in_production`, `test_bepaid_production_combinations_fail_closed`, `test_production_callback_urls_require_https`, `test_missing_mandatory_provider_configuration_fails_fast` |
| PASS | Readiness is dependency/configuration-only and secret-free | `test_readiness_is_read_only_and_secret_free` |
| PASS | Success, equipment failure/unknown, capture/void response loss, refund, forged webhook, replay, and tenant-attack flows retain safe outcomes | Existing `test_fake_equipment_to_settlement_end_to_end`, `test_equipment_to_reconciliation_recovery_end_to_end`, `test_refund_worker_success_uses_capture_uid_and_finalizes_refunded`, `test_refund_response_loss_recovers_by_get_without_second_post` and Task 8A replay/cross-account tests |
| DEFERRED | Live bePaid penetration, production credentials, production load, chargebacks, disputes, wallets, partial refunds | Explicitly outside Task 8A scope |
| DEFERRED | OS-level process termination at every instruction inside a database commit | Durable boundary, stale-lease, response-loss, and retry recovery are covered; process-kill fault injection remains future work |

## Deterministic security commands

```bash
ruff check .
ruff format --check .
mypy app
pytest
pytest -m payment_security
bandit -q -r app -ll
pip-audit --progress-spinner off --skip-editable
gitleaks detect --source . --no-banner --redact
```

Dependency auditing requires advisory-database network access. The local editable AllWashing package is
skipped because it is not a PyPI dependency; all installed third-party packages remain audited. The
ordinary deterministic test suite does not require advisory-network access.
