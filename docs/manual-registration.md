# Manual customer registration and fake payment

Start with `.\run-local.cmd` and wait for `ALLWASHING LOCAL ACCEPTANCE READY`. Then open
http://127.0.0.1:9191.

## Register

1. Select **Register**.
2. Enter a new Belarus phone number, email, username, first and last names, and a password of
   at least 12 characters. Accept the terms.
3. Continue to phone verification. The local development build displays a `DEV code`; enter it.
4. Continue to email verification. Enter the newly displayed email `DEV code`.
5. Finish registration. The backend creates the account and returns the real access/refresh
   token pair used by the app; this is not a frontend-only demo account.
6. Open Profile and confirm the phone and email are verified. A new account has the effective
   FREE subscription without a fabricated paid subscription row.
7. Open Map and confirm the seeded FREE wash is accessible while higher-tier washes are marked
   according to their plan.

Each code is bound to one opaque challenge ID, expires with that challenge, and disappears from
the development endpoint after successful use. The UI contains no hardcoded OTP.

## Sign in and recover access

- **Phone login:** choose the phone tab, request a code, use the displayed development code,
  and sign in.
- **Username/password:** choose that tab and enter the registered username and password.
- **Password reset:** choose **Forgot password**, enter the username/email/phone, use the
  displayed development code, and set a new password. The response remains enumeration-safe.
- **Logout:** use Profile → **Log out**. The backend revokes the refresh session and the app
  clears local tokens.

## Fake wash payment

1. From Map, select an accessible wash and an available station.
2. Reserve it and choose bank-card payment. The app never asks for PAN or CVV.
3. Open the hosted fake checkout. Its development URL authorizes the payment and returns a small
   JSON confirmation.
4. Return to the customer tab. The app polls safe payment state while the local worker processes
   fake equipment and durable settlement.
5. Confirm the wash payment reaches `PAID`. The same worker handles subscription purchase capture
   and active-session top-ups; a successful top-up reaches `SETTLED`.

Saved-card capability may be unavailable. In that case the Payment methods screen intentionally
shows the disabled/unavailable state and does not invent card fields or claim bePaid card-on-file
support.

This workflow uses only fake SMS, fake email, fake payment, and fake equipment. It does not prove
real SMS.BY, SMTP, bePaid, fiscalization, or physical controller integration.
