# Customer accounts

All customer identity remains on the existing `users` row. Migration `0014` adds nullable fields
for legacy compatibility: verified phone time, email and its normalized lookup value, verified email
time, username and its lowercase lookup value, Argon2id password hash, first/last name, update time,
and a session version. Existing `phone` is the canonical E.164 phone field and existing `is_active`
is the account-status control.

## Registration

Registration uses short-lived, single-purpose Redis proof state and never stores a pending password:

1. `POST /api/v1/auth/registration/phone/request-code`
2. `POST /api/v1/auth/registration/phone/verify`
3. `POST /api/v1/auth/registration/email/request-verification`
4. `POST /api/v1/auth/registration/email/verify`
5. `POST /api/v1/auth/register`

The final request contains username, password, names, and terms acceptance. It succeeds only when
the same registration session contains consumed phone and email proofs. Database unique indexes are
the concurrency authority for phone, normalized email, and normalized username. The effective
subscription service returns the configured FREE plan when there is no paid subscription row.

Phones are parsed server-side for Belarus UX and persisted as E.164. Emails are trimmed, syntax
validated, and domain-normalized without case-folding the mailbox local part. Usernames are 3–32
ASCII letters, numbers, dots, or underscores, have no surrounding whitespace, compare lowercase,
and reject reserved service names.

## Profile and security changes

`GET/PATCH /api/v1/users/me` reads and edits names. New email and phone values remain inactive until
their respective authenticated request/verify endpoints consume a proof. Password change verifies
the current Argon2id hash. Password change and recovery increment `session_version`, invalidating all
older access and refresh JWTs, and password change returns a replacement token pair.

Neither password hashes nor challenge secrets appear in response schemas or structured logs.
