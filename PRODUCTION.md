# ÉLORA production preparation — review before spending or switching live

This is a launch candidate, not an applied Render Blueprint. No paid resources,
plan changes, live payment keys, payment provider calls, or deployments are
authorized by this document. Keep the original public demo available until
staging is verified.

## Proposed hosting

Existing workspace: Tanmai Kiran's workspace; region: Singapore.

| Existing resource | Proposed smallest paid compute | Current base price |
| --- | --- | --- |
| elora-store web service | 0.5c-512mb (0.5 CPU, 512 MB) | USD 7/month |
| elora-db PostgreSQL | 0.1c-256mb (0.1 CPU, 256 MB) | USD 6/month |

Base compute total: USD 13/month. PostgreSQL storage, taxes, bandwidth overages,
optional services, and payment transaction fees are additional. Render pricing
lists PostgreSQL storage at USD 0.30/GB/month. Confirm the actual billable
configuration in Dashboard immediately before upgrading. The free database
reported on December 18, 2026 expires December 31, 2026. Export any needed
data before expiration; upgrade only after the owner confirms cost.

Official references:
- https://render.com/pricing
- https://render.com/docs/compute-plans
- https://render.com/docs/configure-environment-variables
- https://render.com/docs/private-network

Do not create a second paid database or web service unnecessarily. First test
with the disposable PostgreSQL CI service or an isolated staging database;
never put real orders into a temporary free database.

## Deploy configuration (after explicit approval and passing tests)

Use the existing Git-backed service; the pull request is the reviewable source.
Do not change the live service while the PR is a draft.

| Setting | Value |
| --- | --- |
| Build | pip install -r requirements-commerce.txt |
| Start | gunicorn --bind 0.0.0.0:$PORT --workers 2 --threads 2 commerce:application |
| Health check path | /health |
| Region | Singapore |
| Database connection | Internal PostgreSQL connection URL from the same workspace/region |
| Public origin | Exact HTTPS URL of the deployed environment, without trailing slash |

Confirm the currently exposed source commit and settings, preserve unrelated
environment variables, and take a database backup before any change. Validate
staging, merge the PR only after review, apply the production config, monitor
the deploy to the live state, then verify HTTP, health, login and logs. Keep the
demo configuration/commit available as a rollback reference; a code rollback
does not undo orders or database changes.

## Environment separation and safe defaults

Configure secrets in Render's Environment page, never in GitHub, chat, a build
log, or JS. No real credentials are included in this repository. Preserve all
unrelated variables. Saving configuration without deploying does not update
running instances; review and deploy deliberately.

| Variable | Staging / test | Production, after launch approval |
| --- | --- | --- |
| DATABASE_URL | Disposable, separate PostgreSQL | Durable internal PostgreSQL |
| ELORA_DB_SCHEMA | elora_staging | elora_v1 (never use staging data) |
| ELORA_PUBLIC_ORIGIN | Actual staging HTTPS origin | https://elora-store-ccb7.onrender.com |
| ELORA_ADMIN_EMAIL | Test admin email | Real administrator |
| ELORA_ADMIN_PASSWORD | Test-only strong password | Secret initial administrator password |
| ELORA_LOCAL | Unset | Unset |
| ELORA_SAMPLE_CATALOG | 1 for sample staging only | Unset |
| ELORA_ORDERS_ENABLED | Unset (no real COD) | 1 only after inventory and fulfillment verification |
| ELORA_CATALOG_VERIFIED | Unset | 1 only when owner verifies catalogue and fulfillment |
| ELORA_RAZORPAY_ENABLED | 1 after test keys have been configured | 1 only after all payment checks |
| ELORA_PAYMENT_MODE | test | live |
| RAZORPAY_KEY_ID | Test key ID | Live key ID |
| RAZORPAY_KEY_SECRET | Secret test value | Secret live value |
| RAZORPAY_WEBHOOK_SECRET | Separate secret for test endpoint | Separate live endpoint secret |
| ELORA_LIVE_PAYMENTS_CONFIRMED | Unset | 1 only after explicit live-payment approval |

Test and production require distinct credentials and databases. Never reuse
staging sample data, real customer information or payment IDs across modes.
Live payment configuration is rejected unless live mode, verified catalogue,
real orders, HTTPS deployment and explicit live-payment confirmation agree.

## Razorpay merchant setup (owner)

1. Open https://dashboard.razorpay.com/ and create or access the merchant
   account. Complete the provider's applicable verification/onboarding and add
   the verified site URL. Do not send identity or bank details to the repo or
   chat.
2. In Test Mode, generate test API keys. Enter key ID and secret privately in
   the staging environment. Configure automatic payment capture in accordance
   with Razorpay's current dashboard/documentation.
3. In Test Mode, create a webhook endpoint at the **staging** HTTPS origin
   followed by `/api/webhooks/razorpay`. Create a separate random webhook secret
   and enter the exact same secret in staging's RAZORPAY_WEBHOOK_SECRET.
   Subscribe to `payment.captured` and `refund.processed`; configure alerts and
   check delivery history.
4. Use the official sandbox payment instruments in the hosted Razorpay
   checkout. Test success, failure, modal dismissal/retry, delayed capture,
   duplicate callbacks, invalid amounts/signatures and refunds.
5. Independently check the provider dashboard for actual captured status and
   verify the corresponding store order. Never dispatch an awaiting-payment,
   test, expired or review-required order.
6. Only after account activation, real catalogue, customer policies, refunds
   and fulfillment are approved, generate separate live credentials and
   configure the production webhook. Enable live mode deliberately, not by
   merely replacing test keys. Test with an approved low-value transaction
   only when the owner expressly authorizes it.

References:
- https://razorpay.com/docs/payments/payment-gateway/web-integration/standard/integration-steps/
- https://razorpay.com/docs/payments/dashboard/account-settings/api-keys/

## Payment design

The server determines amount in paise from prices, coupon and shipping,
reserves stock atomically, and creates a Razorpay Order via the official HTTPS
API. The browser receives only the public key ID, provider order ID and total.
The provider-hosted checkout handles card/UPI entry; ÉLORA never receives raw
card details. A successful callback needs a valid server-generated HMAC and
a fresh provider lookup demonstrating a matching, captured INR payment.
Signed webhooks are verified on the original bytes and record event IDs;
replayed notifications and checkout retries are idempotent.

Pending payments hold stock for 30 minutes. Expired holds are released before
authenticated cart/checkout/resume mutations or through the admin cleanup
button. If a payment is captured after release, do not ship or silently
charge again: the order enters Payment review and requires human reconciliation.
Refund webhooks likewise flag Refund review, and online orders cannot be
cancelled through normal order status transitions.

**Outstanding before live payments:** automatic scheduled reservation cleanup,
operational alerts, authenticated staff reconciliation of review/fully or
partially refunded payments, verified refund and restock procedures, account
recovery and verification, and genuine end-to-end Razorpay sandbox testing with
the merchant account. No automated refunds or real payment activation are
performed by this candidate. Review cases must not be dispatched.

## Test suite

```bash
pip install -r requirements-commerce.txt
python -m unittest discover -s tests -v
node --check static/commerce.js
```

To exercise PostgreSQL, use a disposable local PostgreSQL named elora_test
and set ELORA_TEST_DATABASE_URL locally; the fixture will refuse remote hosts
and other database names, and creates a unique schema per test. The optional
GitHub Actions workflow uses a disposable PostgreSQL 18 service on a standard
public-repository runner. Never substitute a production DATABASE_URL.

Provider tests use synthetic mocked payments; they do not make live or sandbox
network requests. Passing local tests is not equivalent to merchant-sandbox
verification.
