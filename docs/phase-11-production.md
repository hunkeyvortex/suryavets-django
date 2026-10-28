# Phase 11: production configuration

The application uses SQLite locally when `DATABASE_URL` is empty. On Render, provide a PostgreSQL `DATABASE_URL`; `dj-database-url` selects it automatically.

Required Render environment variables:

- `DJANGO_SECRET_KEY`: a unique, long random secret.
- `DEBUG=False`
- `DATABASE_URL`: Render PostgreSQL internal connection URL.
- `DJANGO_ALLOWED_HOSTS`: the Render hostname, and later `suryavets.com,www.suryavets.com`.
- `CSRF_TRUSTED_ORIGINS`: comma-separated HTTPS origins, for example `https://your-service.onrender.com,https://suryavets.com,https://www.suryavets.com`.

Use `DJANGO_EMAIL_BACKEND=shop.mail_backends.BrevoEmailBackend` with the verified sender and private Brevo settings described in `docs/production-order-email.md`. HSTS defaults to zero until the final HTTPS domain is confirmed; increase it deliberately after acceptance.

Static files are served by WhiteNoise after `collectstatic`. Production uses Cloudinary for persistent media; local development may still use local files. Do not rely on Render's filesystem for product uploads. The October 6 migration report verified 5,245 cloud-hosted references; that historical report is not a fresh production audit or proof that every product has assigned artwork.
