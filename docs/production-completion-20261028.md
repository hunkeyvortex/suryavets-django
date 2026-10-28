# Production completion audit — 28 October 2026

## Scope and release decision

Inspected master at `fe0ba65` (Finalize order alert and confirmation emails).
Tracked working tree was clean; existing untracked exports, media, helper scripts
and review artifacts were preserved. No production writes, real email sends,
uploads, Razorpay activation, domain changes or deployments were performed.
Commit locally only: master auto-deployed on Render in the previous session, so
pushing is deferred until explicit deployment approval or auto-deploy is disabled
by the owner. This audit is NOT final launch acceptance.

## Implemented and verified locally

- Existing Django `suryavets` configuration / `shop` app retained; no rebuild.
- Database-driven catalog, variants, search, pricing, image resolver and cart.
- Checkout/order snapshots, coupon validation, inventory movements and ledger.
- Customer authentication/accounts, ownership checks, tracking and staff CRM.
- Contact/newsletter persistence and password-reset gating have regression tests.
- Brevo outbox: admin on successful placement; customer only on confirmation.
  Unique per-order/audience keys, row claims and provider idempotency prevent
  duplicate enrollment; ambiguous sends require reconciliation, not blind retry.
  Legacy NULL-key outbox rows are excluded; no historical backfill was added.
- Production configuration validates secret, hosts, PostgreSQL, external media
  and HTTPS site origin. WhiteNoise/static collection and no-index exist.
- Homepage already caps approved top-selling selections at eight. No rewrite is
  needed and no products were automatically approved or labeled as bestsellers.

## Validation results

- After fixes: `check` passed; `makemigrations --check --dry-run` found no changes.
- Full `test shop --noinput`: 372 tests, OK, 14 optional tests skipped (358 passed).
- Explicit homepage-browser, simulated-purchase-browser and media-command run:
  16 tests, all passed; no real emails or charges.
- Homepage fixture widths: 320, 360, 375, 390, 412, 430, 768, 1024, 1440 px.
  Browser assertions cover overflow, trust-box row, grid, tabs, eight cards and
  selected-variant purchase. The 390px screenshot was inspected. This is not
  a claim that every production/account/CRM page was visually checked at all sizes.
- Local outbox dry-run: zero eligible pending notifications; no sends/changes.
- `git diff --check`: passed (line-ending notices only).

## Actual live verification (read-only)

Render origin: https://suryavets-django.onrender.com

- Homepage and Dog collection render in the browser.
- All 11 homepage images loaded, including five Cloudinary category images.
- Dog first page still has nine image elements without source assignments.
  Ranitidine photo loaded; other off-screen lazy images were not classified as
  broken merely because they had not loaded yet.
- No Top Selling Products section is present on the live homepage.
- `/health/`: HTTP 200, `{"status":"ok"}` (database query succeeds).
- `/robots.txt`: HTTP 200, Disallow `/`; no-index response header retained.
- `/sitemap.xml`, search, login, register and contact return HTTP 200.
- Anonymous `/crm/orders/` redirects to staff login; `/account/orders/` redirects
  to customer login. Redirected 200 responses do not mean private data is public.
- LACTOGEN NO 2 page still returns HTTP 200; its previous removal request is not
  complete. Do not delete order history: obtain current production-write approval
  and archive this specific product through CRM.
- Actual current Render commit, private environment, migration table, scheduled
  worker and Brevo delivery logs were not authenticated/reverified this session.
- No live order, coupon, registration, newsletter or contact form was submitted.

## Media status and fixes

The October 6 operator report records 5,245/5,245 remote references verified,
zero errors/missing references: 2,389 previously hosted and 2,856 uploaded and
mapped in that run. This is historical evidence, not a fresh full remote audit.
An uploaded file is not proof that each product/pack has a correct assignment.
Do not bulk upload again merely because cards have missing image assignments.

The command already uses deterministic hashed names, non-overwriting uploads,
shared-path caching, base-manager enumeration (including archived images), and
compare-and-set database updates after successful upload. Source URLs and
product/image relationships are not rewritten.

This patch adds bounded HEAD requests (5-second connect / 20-second read), a
45-second upload timeout and per-name remote lookup caching. Only a 404 means
absent: timeout/403/5xx leaves references unchanged. Cloud-backed dry-run can now
verify remote references without a local media directory (useful on Render).
No full remote scan or upload was run today. Read the summary: errors=0 alone is
not completion; require missing_local=0, would_upload=0 and
already_cloud_hosted=total_references with remote_checked=true.

## Homepage publishing steps

Local snapshot today: 6,697 products, zero catalog-review events, zero manually
selected products, zero homepage product cards. These are LOCAL counts; the
production database was not queried directly for approval counts.

1. Staff sign in at `/crm/login/` with access_crm/view_product/change_product.
2. In `/crm/inventory/`, inspect each intended canonical product's exact packs,
   price, SKU, artwork and real stock. Open its Review page and approve only
   verified identities; keep unresolved records on hold.
3. In `/crm/merchandising/`, select the intended families (up to eight for display).
   Check **Curated for homepage** and **Best Seller**, set rank, and save.
4. Use Best Seller only with business evidence. Otherwise choose Featured: the
   existing fallback is correctly titled Featured picks, not a fabricated rank.
5. Reload home. A latest hold, invalid/zero price, unavailable variant, inactive
   family or unresolved P0 evidence still excludes a card. Do not bypass safety.

## Remaining acceptance issues

| Priority | Issue | Required action |
|---|---|---|
| P0 | Catalog identity, prices and physical stock not signed off | Owner reviews intended launch catalog; hold unsafe records; no fabricated stock |
| P0 | Database durability / recovery unverified today | Check Render expiry immediately: October 6 notes recorded 31 October expiry; confirm current plan/expiry, fresh backup and isolated restore test before launch |
| P0 | Live order/email acceptance incomplete | After authorization, one new labeled COD test order: admin only on placement, customer only on Confirmed, none on Processing; verify inbox and Brevo logs |
| P0 | Final operational acceptance / domain cutover | Owner approves checkout, shipping, policies and supported payment methods; leave Shopify live and SITE_NOINDEX enabled until explicit cutover approval |
| P1 | Homepage approved selections empty | Complete CRM review and merchandising steps above |
| P1 | Product/variant artwork gaps | Correct exact-pack assignments using owned, verified images; no random packaging |
| P1 | LACTOGEN removal unfinished | Explicitly authorize production archive of lactogen-no-2-400gm |
| P1 | Password reset / email retries not operationally verified | Verify PASSWORD_RESET_EMAIL_ENABLED and sender; provision/verify outbox retry process; reconcile unknown outcomes manually |
| P1 | SEO redirect coverage not verified | Review generated Shopify URL mappings and explicitly publish approved redirect artifact; preserve no-index until cutover |
| P1 | Live mobile/account/CRM acceptance incomplete | Local fixture tests passed; review actual catalog and authenticated production pages on devices |
| P2 | HSTS rollout and monitoring polish | Set HSTS deliberately after final HTTPS domain acceptance; monitor latency/errors and mail queue |

Razorpay stays disabled. Online-payment test coverage uses a mock; live payment
activation is a separate approved task, not evidence of production readiness.

## Commands (PowerShell)

Local validation — no real emails/payments; do not run the web server in a
production-connected terminal:

```powershell
Set-Location C:\Users\danyb\Desktop\suryavets-django
$env:DATABASE_URL = ''
$env:ORDER_EMAIL_ENABLED = 'False'
$env:PASSWORD_RESET_EMAIL_ENABLED = 'False'
$env:RAZORPAY_ENABLED = 'False'
.\.venv\Scripts\python.exe manage.py check
.\.venv\Scripts\python.exe manage.py makemigrations --check --dry-run
.\.venv\Scripts\python.exe manage.py test shop --noinput
.\.venv\Scripts\python.exe manage.py send_order_notifications --dry-run
```

Responsive and simulated purchase tests (existing installed runtimes):

```powershell
$env:SURYA_BROWSER_NODE = 'C:\Program Files\nodejs\node.exe'
$env:SURYA_PLAYWRIGHT_MODULE = 'C:\Users\danyb\Documents\ChatGPT\suryavets-django\node_modules\playwright'
$env:SURYA_BROWSER_EXECUTABLE = 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
.\.venv\Scripts\python.exe manage.py test shop.test_home_discovery_browser shop.test_purchase_browser shop.test_cloudinary_migration --noinput
```

Read-only remote media verification: use a separate terminal with the intended
database URL and Cloudinary settings supplied privately, as documented in
`production-media-migration.md`. Then:

```powershell
python manage.py migrate_media_to_cloudinary --dry-run
python manage.py showmigrations shop
python manage.py send_order_notifications --dry-run
```

Render required variables: DEBUG=False; strong DJANGO_SECRET_KEY; PostgreSQL
DATABASE_URL; explicit DJANGO_ALLOWED_HOSTS/CSRF_TRUSTED_ORIGINS; HTTPS
PUBLIC_SITE_URL; SITE_NOINDEX=True; Cloudinary MEDIA_STORAGE_BACKEND plus
CLOUDINARY_CLOUD_NAME/API_KEY/API_SECRET. Brevo: DJANGO_EMAIL_BACKEND=
shop.mail_backends.BrevoEmailBackend, BREVO_API_KEY, verified DEFAULT_FROM_EMAIL,
ORDER_NOTIFICATION_EMAIL, ORDER_EMAIL_ENABLED and ORDER_EMAIL_AUTO_SEND.
Use BREVO_SANDBOX=False only for explicitly enabled live delivery. Do not print
secrets. No settings were changed on Render during this audit.

Backup runbook: provision pg_dump/pg_restore, set connection settings privately,
use `pg_dump --format=custom --no-owner --no-acl --file=<private-backup-path>`;
check `pg_restore --list <private-backup-path>` and restore to a NEW isolated
database using `pg_restore --no-owner --no-acl --dbname=<isolated-db> <backup>`.
Verify counts and app behavior there; never restore over the live database.
Backups contain customer data: keep them private/encrypted, off-repository, with
retention and a scheduled owner. Listing a dump alone is not a restore test.

See `production-order-email.md` for the one-order test and exact email settings.
