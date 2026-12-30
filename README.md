# Sanskar One — school ERP MVP

Mobile-first school administration for Nursery, LKG, UKG and Classes 1–8. Independent Flask implementation (not a Frappe installation), selected to keep initial deployment simple. **Pilot only; not production-certified.** This repository is public: never commit school records, photographs, real UPI IDs or credentials.

## Admissions and school registers

Read the [principal’s workflow, fee rules, examples and migration checklist](docs/school-registers.md). The principal can admit a student with three months of tuition, I-card, tie + belt, a separate exam fee and three months of conveyance for riders. Monthly billing skips charges already issued. One cash or manually verified UPI receipt can settle portions of multiple siblings’ fees. The parent card, April–March class register and daily diary read the same allocations. The staff register combines camera attendance, holidays and recorded leave.

**Existing installations** should stop the server and back up the database before running `python -m flask --app app init-db`. This version rebuilds the fee and payment tables to support separate charge types. Existing invoice IDs are retained. Review the migration assumptions in the guide before continuing.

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

## Local demo on Windows (PowerShell)

From the project directory, stop any running server with Ctrl+C, then:

```powershell
git pull --ff-only
python -m pip install -r requirements.txt
$env:SECRET_KEY = (python -c "import secrets; print(secrets.token_hex(32))")
$env:ADMIN_USERNAME = "principal"
$env:ADMIN_PASSWORD = "LocalPrincipal-2026!"
$env:DEMO_PASSWORD = "LocalDemoOnly-2026!"
$env:COOKIE_SECURE = "0"
$env:LOCAL_DEMO = "1"
python -m flask --app app init-db
python -m flask --app app seed-demo
python -m flask --app app run --host 127.0.0.1 --port 8000
```

Open http://127.0.0.1:8000. These example passwords are for synthetic data and loopback-only use. Passwords apply at first initialization; existing accounts keep their previous passwords. Demo mode uses instance/sanskar_demo.sqlite3 instead of the regular database. Open a private/incognito browser window to log in as demo.parent or demo.teacher with DEMO_PASSWORD while keeping the principal session in the normal window. Seed data includes one sample student per academic level and an ₹850 monthly invoice per student. In the parent account select the invoice, simulate a successful UPI payment, then refresh the principal dashboard to see the balance update and inspect the ledger. No bank transaction occurs. Test payments cannot affect the regular database. Localhost camera works on supported browsers with permission; testing from a separate phone requires a future HTTPS deployment.

The supplied emblem is included as a compressed web asset; for the full-resolution original, put the PNG in instance/school-logo.png (ignored by Git). The design is inspired by Windows XP Silver, not an official Microsoft theme.

## Features
- Admin provisions teacher/parent accounts and edits student names and class assignments.
- Teachers record attendance for their assigned class; admin can record any class.
- Staff use live camera capture for IN/OUT; server timestamps, photo review by administrator, duplicate daily event protection. Camera is evidence, not biometric identity or liveness verification. Admin fallback available; disclose photo policy to staff and retain only as necessary.
- Fee invoices, manual cash recording, parent-specific fee portal, payment ledger and printable receipt.
- Cashfree sandbox hosted checkout, signed webhook and provider-side payment verification. Sandbox records are isolated from actual cash ledger by a distinct TEST channel and do not clear actual invoices. There is no live online payment gateway. Manual UPI entries record credits independently verified by the principal. Merchant onboarding, end-to-end sandbox testing, domain whitelisting and independent security review needed.
- Password hashing, CSRF, role and object authorization, session expiry, parameterized queries, basic login throttling and audit events.

## Sandbox payments
Set CASHFREE_APP_ID, CASHFREE_SECRET and PUBLIC_BASE_URL to your HTTPS test deployment. Configure a Cashfree PAYMENT_SUCCESS_WEBHOOK to /webhook/cashfree. Use only synthetic student/parent data and sandbox phone numbers. Use the parent's portal to test a fee. This is not a verified live integration. Cashfree docs: https://www.cashfree.com/docs/payments/online/web ; never accept payment success based on a redirect. A private configurable UPI_ID may be set as a placeholder but is not used to settle or verify payments.

## Pilot deployment checklist
Use HTTPS, reverse proxy rate limiting, private persistent disk, encrypted volume and backups, restore test, unique secrets, restricted access, MFA via an identity provider, dependency audit, staff consent/notice and photo deletion policy. No data in GitHub. SQLite is suitable only for limited single-instance pilot usage; migrate to PostgreSQL before broader use. No automatic payroll, GPS enforcement, MFA, password reset, offline mode, full accounting, or production payment settlement in this MVP. Do not enter actual child data until a security/privacy review is complete.

## Family accounts and reversible records (v0.3)
After pulling, rerun `python -m flask --app app init-db` to apply schema migrations, then `seed-demo` in LOCAL_DEMO mode to link two sample children in different classes to demo.parent. Principal can archive or restore students and deactivate/restore teacher, staff and parent accounts. Historical fees and attendance are retained. Staff accounts have camera attendance but no assigned classroom. Deactivation revokes existing sessions.

Parent selects multiple unpaid invoices, reviews the total and confirms one simulated payment. All selected invoices settle atomically, with one family transaction ID and separate ledger allocations. Principal totals and existing fee rows refresh every five seconds. Teachers cannot view financial records. Parent-initiated combined checkout is LOCAL_DEMO only; no actual UPI payment occurs. A real direct-to-school UPI flow requires merchant-bank/API onboarding and verified reconciliation; payer bank, payee bank and payment network necessarily process transactions. Do not use a personal UPI ID or expose actual school data in this public repo.
