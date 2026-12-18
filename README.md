# Sanskar One — school ERP MVP

Mobile-first school administration for Nursery, LKG, UKG and Classes 1–8. Independent Flask implementation (not a Frappe installation), selected to keep initial deployment simple. **Pilot only; not production-certified.** This repository is public: never commit school records, photographs, real UPI IDs or credentials.

## Run
Python 3.12 recommended.
```sh
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Set SECRET_KEY to output of python -c "import secrets; print(secrets.token_hex(32))"
# Set ADMIN_PASSWORD to a unique strong password (at least 14 characters)
flask --app app init-db
flask --app app run
```
Open http://localhost:5000; use ADMIN_USERNAME and ADMIN_PASSWORD. Local HTTP requires COOKIE_SECURE=0; production MUST use HTTPS and COOKIE_SECURE=1. Keep database on a private persistent disk. Never use Flask dev server outside local testing.

## Features
- Admin provisions teacher/parent accounts and edits student names and class assignments.
- Teachers record attendance for their assigned class; admin can record any class.
- Staff use live camera capture for IN/OUT; server timestamps, photo review by administrator, duplicate daily event protection. Camera is evidence, not biometric identity or liveness verification. Admin fallback available; disclose photo policy to staff and retain only as necessary.
- Fee invoices, manual cash recording, parent-specific fee portal, payment ledger and printable receipt.
- Cashfree sandbox hosted checkout, signed webhook and provider-side payment verification. Sandbox records are isolated from actual cash ledger by a distinct TEST channel and do not clear actual invoices. No real-money payment mode is enabled. Merchant onboarding, end-to-end sandbox testing, domain whitelisting and independent security review needed.
- Password hashing, CSRF, role and object authorization, session expiry, parameterized queries, basic login throttling and audit events.

## Sandbox payments
Set CASHFREE_APP_ID, CASHFREE_SECRET and PUBLIC_BASE_URL to your HTTPS test deployment. Configure a Cashfree PAYMENT_SUCCESS_WEBHOOK to /webhook/cashfree. Use only synthetic student/parent data and sandbox phone numbers. Use the parent's portal to test a fee. This is not a verified live integration. Cashfree docs: https://www.cashfree.com/docs/payments/online/web ; never accept payment success based on a redirect. A private configurable UPI_ID may be set as a placeholder but is not used to settle or verify payments.

## Pilot deployment checklist
Use HTTPS, reverse proxy rate limiting, private persistent disk, encrypted volume and backups, restore test, unique secrets, restricted access, MFA via an identity provider, dependency audit, staff consent/notice and photo deletion policy. No data in GitHub. SQLite is suitable only for limited single-instance pilot usage; migrate to PostgreSQL before broader use. No automatic payroll, GPS enforcement, MFA, password reset, offline mode, full accounting, or production payment settlement in this MVP. Do not enter actual child data until a security/privacy review is complete.
