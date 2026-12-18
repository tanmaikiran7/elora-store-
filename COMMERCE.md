# ÉLORA commerce — development candidate

See [PRODUCTION.md](PRODUCTION.md) for Razorpay test-mode setup, paid hosting estimates and required launch gates.

The public Render service is intentionally unchanged. `demo:application` is a
read-only preview; the candidate is `commerce:application`. The two entry
points have separate HTML/JavaScript. The candidate keeps the existing brand,
catalogue layout, images and shopping interface.

## Local verification

From the repository root:

```bash
python -m unittest discover -s tests -v
node --check static/commerce.js
ELORA_LOCAL=1 ELORA_SAMPLE_CATALOG=1 python commerce.py
```

Open http://127.0.0.1:8000. For local-only administration, supply a test admin
email and password through environment variables before starting. Never commit
real credentials. Local data is stored in `commerce.db`; delete only an
unneeded test database. The local demo seed is **sample data**, not verified
stock. The candidate defaults to no checkout.

## Proposed production configuration (not deployed)

Before any launch, ensure the PostgreSQL database has a durable plan, retention
and backups. The free database observed during the December 18 review expires
December 31, 2026; do not rely on it for real customer data. Test the PostgreSQL
path on a separate, disposable database before switching the running service.
The candidate creates a dedicated `elora_v1` schema and does not modify the
legacy preview's data or tables. Verify that the database role has permission
to create/use this schema. Do not point the local SQLite development process
at production.

Render candidate build command:

```bash
pip install -r requirements-commerce.txt
```

Candidate start command:

```bash
gunicorn --bind 0.0.0.0:$PORT --workers 2 --threads 2 commerce:application
```

Set HTTP health check path to `/health` (database readiness). Configure the
following values in Render's secret/environment settings, not the repository:

| Variable | Purpose |
| --- | --- |
| DATABASE_URL | PostgreSQL connection string (required for hosted mode) |
| ELORA_PUBLIC_ORIGIN | Exact HTTPS storefront origin, e.g. https://elora-store-ccb7.onrender.com |
| ELORA_ADMIN_EMAIL | Initial administrator email (optional but needed for an admin) |
| ELORA_ADMIN_PASSWORD | Initial administrator password, at least 12 characters; do not log |
| ELORA_SAMPLE_CATALOG | Leave unset for real catalogue; only set to 1 in test/staging |
| ELORA_CATALOG_VERIFIED | Leave unset until inventory, pricing, tax, shipping and fulfillment are verified |
| ELORA_ORDERS_ENABLED | Leave unset until launch is explicitly authorized; set both this and CATALOG_VERIFIED=1 only for verified real COD |
| ELORA_LOCAL | Leave unset on Render; only set to 1 for localhost development |

The admin bootstrap creates the account once and does not reset its password on
restart. Never set production credentials in the public repository. The app
uses HTTPS host-only Secure/HttpOnly cookies in hosted mode. Customer passwords
are salted and hashed; the database stores only session-token digests.
Authentication requests have database-backed rate limits; state-changing
requests require exact origin and (except registration/login) a session CSRF
token. Admin roles and customer data ownership are checked server-side.

The candidate can accept real cash-on-delivery orders *only* after activation. Razorpay test checkout is separately configurable; live payment mode requires explicit activation and additional verification.
Checkout reserves inventory in a transaction, uses a per-customer request
identifier for idempotency, and stores an order history. Order status changes and
cancellation/restocking are admin-only; a review requires a delivered order.
The existing order and product management interface is retained.

## Launch gates

- Deploy to a test/staging environment, run the end-to-end checkout journey and
  verify separate customer accounts, permissions, CSRF, expiry and logout.
- Run the suite using a disposable PostgreSQL instance (see PRODUCTION.md).
- Review rate limits behind Render's proxy, operational monitoring, database
  backup/restore, secret rotation, password recovery and email verification.
- Provision the administrator and verify inventory/prices and all real product
  images; add stock and catalogue through the admin dashboard. No sample data
  should become orderable in a real shop.
- Confirm fulfillment coverage, shipping rates, taxes, cancellation/refund
  policy, privacy policy, contact/support, and consent workflow before taking
  customer details or orders. Current shipping calculation is provisional.
- Complete genuine Razorpay sandbox checkout tests and merchant activation,
  implement staff refund reconciliation and operational alerts, and test real
  fulfillment before enabling live payments. The candidate includes a payment
  integration, but the mocked tests are not a live provider verification.
- Add automated PostgreSQL integration testing, durable hosting, accessibility
  and mobile testing, and customer account recovery before opening publicly.

No changes to the running Render service, production database, or primary
GitHub branch are needed to review this candidate.
