# Payment security incident runbook

This runbook is for sandbox-era operational preparation. Do not paste secrets, card data, raw Authorization headers, or raw provider payloads into tickets or chat. Do not directly edit payment states in PostgreSQL as routine incident handling. Financial mutations must use audited workflows.

## First-response rules

1. Preserve the payment ID, refund ID, provider-operation database ID, merchant-account ID, correlation/request ID, timestamps, and safe error codes.
2. Restrict access to the incident record and remove any accidentally pasted credential or card value.
3. Pause only the narrowly affected worker/account when ongoing mutation risk is credible; do not disable unrelated tenants.
4. Treat `UNKNOWN` and provider not-found as unresolved, never as success or non-execution.
5. Use GET-only provider reconciliation for ambiguous CAPTURE, VOID, and REFUND operations. Never create a replacement RequestID.
6. Escalate inconsistent bindings, duplicate provider UIDs, multiple strict reconciliation matches, or exhausted reconciliation to financial support/security review.
7. Record every operator decision through an audited application workflow. Database queries may diagnose; direct state mutation is not the repair mechanism.

## Webhook signature failures spike

- Confirm the failure rate, affected shop IDs, source networks, and whether failures are Basic authentication, signature, content type, or size errors.
- Verify clock-independent facts: active account binding, configured public key fingerprint, and provider rotation notices. Never log the key contents.
- If credential compromise is plausible, suspend the affected merchant account and rotate the webhook/authentication material through the credential system.
- Do not relax signature verification or accept unsigned events. Reprocess only provider-verifiable events through an audited recovery procedure.

## Payment stuck in AUTHORIZATION_PENDING

- Verify the bound account and hosted-checkout identifier.
- Query provider status using the trusted stored identity; do not accept browser/deep-link success parameters.
- If positive authorization evidence is unavailable, keep the payment pending or move it to the supported review workflow. Do not start equipment manually from client evidence.

## Equipment outcome UNKNOWN

- Stop automatic financial guessing. Confirm the payment/session remain in manual review and that neither CAPTURE nor VOID was enqueued from the unknown result.
- Investigate controller logs using the immutable equipment-command idempotency key.
- If the controller can prove `ALREADY_EXECUTED` through the supported adapter contract, resume the audited processor. Otherwise retain manual review.

## CAPTURE UNKNOWN

- Preserve the original RequestID, tracking ID, authorization parent UID, amount, currency, and merchant account.
- Inside the configured provider-idempotency safety window, only the identical endpoint/body/RequestID may retry.
- Outside the window, stop POST and run GET-only reconciliation. Successful strict evidence may produce PAID; zero results remain unresolved; mismatch or exhaustion requires review.

## VOID UNKNOWN

- Follow the CAPTURE UNKNOWN procedure with the authorization UID as parent.
- Do not mark CANCELLED until a successful VOID is strictly proven.
- Never enqueue CAPTURE while the VOID direction exists or remains ambiguous.

## REFUND UNKNOWN

- Preserve the refund record, refund operation, original capture UID, stable RequestID, amount, currency, account, and tracking ID.
- Do not cancel locally, issue a new refund, or restore PAID.
- Reconcile by known refund UID or strict tracking results. Only positive provider evidence produces REFUNDED; exhaustion requires manual review.

## Reconciliation exhausted

- Confirm attempt/time bounds, last safe query result, account binding, and immutable identifiers.
- Keep the payment/refund in manual review. Escalate to provider support using safe transaction identifiers, never credentials or card data.
- Document the external resolution and use an approved audited repair workflow when one exists. Do not directly update database enums.

## Merchant credential suspected leaked

- Suspend the affected account to stop new operations without rerouting existing payments.
- Rotate Shop Secret and webhook verification material in the credential store, then update the credential reference through the controlled account workflow.
- Review authentication failures, provider operations, refunds, and audit events for the affected merchant/time range.
- Do not reactivate until callback URLs, sandbox/production mode, merchant identity, and readiness checks pass.

## Duplicate provider event

- Compare provider event identity and sanitized transaction facts.
- Confirm one `PaymentEvent`, one wash session, and one START command for a replay. Semantic duplicates with different byte hashes must still have one business effect.
- Multiple distinct provider transactions matching one local operation are not auto-selected; escalate to manual review.

## Provider outage

- Keep ambiguous operations UNKNOWN and retain their RequestIDs.
- Allow bounded configured retries only where safe; use reconciliation after the POST safety window.
- Do not switch existing payments to another merchant/provider account and do not enable the fake adapter as fallback.

## Suspected double charge

- Freeze further financial processing for the affected payment and gather the authorization, CAPTURE/VOID operations, RequestIDs, provider UIDs, and strict provider status.
- Verify the CAPTURE/VOID uniqueness invariant and check for multiple provider transactions.
- Do not issue an automatic refund as a diagnostic step. Escalate confirmed cases through the approved full-refund workflow and provider support.

## Suspected incorrect refund

- Preserve the capture and refund UIDs, refund RequestID, amount, account, actor, and audit trail.
- Stop additional refund attempts. A refund cannot be voided locally by changing its status.
- Confirm provider truth through GET-only reconciliation and coordinate recovery through financial support and the provider.

## Closure

- Record root cause, affected identifiers/tenants, provider evidence, customer impact, credential actions, and audited remediation.
- Add or strengthen a deterministic regression test for any newly understood failure mode.
- Confirm no secret or card data remains in incident artifacts before retention.
