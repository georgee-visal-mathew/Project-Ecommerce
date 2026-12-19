# Deploying ShOpkart

The project is ready to run on any host that runs Python (Render, Railway, a VPS…).
Render is set up out of the box through [`render.yaml`](render.yaml).

## Before you deploy

1. **New Razorpay keys.** The old test keys were public on GitHub. In the Razorpay
   dashboard, generate new keys. Use `rzp_test_…` keys until you have tested a full
   order on the live site, then switch to live keys (Razorpay needs your business
   KYC approved for live mode).
2. **Your own images.** Replace banner and product photos you don't have the rights to.
3. **Read the policy pages** (`/terms`, `/privacy`, `/refund-policy`, `/shipping-policy`,
   `/contact`) and make sure they match how you actually run the shop: return window,
   delivery times, what can't be returned. The wording lives in `ecommerce/templates/policies/`;
   numbers like the return window are settings (see `.env.example`). They're a sensible
   starting point, not legal advice: have them checked if you're unsure.
4. **Push your latest code to GitHub** — Render deploys from the repository.

## Deploy on Render

1. Sign in at render.com and connect your GitHub account.
2. **New → Blueprint**, pick the `Project-Ecommerce` repository. Render reads
   `render.yaml` and proposes:
   - **shopkart** — the website (small paid plan, with a 1 GB disk for uploaded images)
   - **shopkart-db** — a PostgreSQL database (small paid plan)

   Check the prices shown before you confirm; you can change plans later.
3. Render asks for the values marked `sync: false`:
   | Setting | What to enter |
   |---|---|
   | `RAZORPAY_KEY_ID` / `RAZORPAY_KEY_SECRET` | Your new Razorpay keys |
   | `RAZORPAY_WEBHOOK_SECRET` | A long random string you make up (e.g. from a password generator). You'll paste the same one into Razorpay in step 6. |
   | `SHOP_LEGAL_NAME` | Your registered business name (or your own name, if you're a sole trader) |
   | `SHOP_EMAIL` / `SHOP_PHONE` | The support email and phone customers should use |
   | `SHOP_ADDRESS` | Your full business address |
   | `SHOP_JURISDICTION_CITY` | The city whose courts handle disputes (usually where the business is registered) |
   | `EMAIL_HOST`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD`, `DEFAULT_FROM_EMAIL` | Your email service's SMTP details. See [Order emails](#order-emails) below. |
   | `DJANGO_SUPERUSER_USERNAME` | The admin login you want |
   | `DJANGO_SUPERUSER_EMAIL` | Your email |
   | `DJANGO_SUPERUSER_PASSWORD` | A strong password (used only the first time, to create the admin) |
4. Click **Apply**. The first deploy takes a few minutes. When it is live, open the
   `https://shopkart-….onrender.com` link. On first start the site:
   - creates the database tables,
   - loads your 7 categories and 24 products (`shop/fixtures/catalog.json`),
   - copies their images onto the disk,
   - creates your admin account.
5. Log in at `/admin/` to manage products, stock and orders.
6. **Set up the Razorpay webhook**, so an order is confirmed even when a customer pays
   and closes the tab before returning to the site. In the Razorpay Dashboard, open
   **Webhooks** (under Account & Settings) and add one (do it in Test mode now, and again
   in Live mode when you switch):
   - **Webhook URL:** `https://<your-site>/cart/razorpay/webhook`
   - **Secret:** the same value as `RAZORPAY_WEBHOOK_SECRET`
   - **Active events:** `payment.captured` and `order.paid`

   Then place a test order and check in the Razorpay webhook's delivery log that it
   received a `200` response.

Every later `git push` to `master` redeploys automatically.

### Payments: how orders get confirmed

An order is marked paid by whichever comes first: the customer returning to the site,
Razorpay's webhook, or the `reconcile_payments` check (which runs at every start-up and
can be run by hand: `python manage.py reconcile_payments --days 14`). If a customer says
they paid but their order isn't under **My Orders**, run that command from the Render
**Shell** tab.

### Order emails

When an order is paid, the customer gets a confirmation email and you get a new-order
alert (sent to `SHOP_ORDER_ALERT_EMAIL`, or `SHOP_EMAIL` if that isn't set). Any service
that offers SMTP works. Two common choices (check the provider's own SMTP page for the
current details and sending limits):

| | Brevo (free tier available) | Gmail |
|---|---|---|
| `EMAIL_HOST` | `smtp-relay.brevo.com` | `smtp.gmail.com` |
| `EMAIL_PORT` | `587` | `587` |
| `EMAIL_HOST_USER` | Your Brevo SMTP login | Your Gmail address |
| `EMAIL_HOST_PASSWORD` | A Brevo SMTP key | A Google **app password** (needs 2-Step Verification), not your normal password |
| `DEFAULT_FROM_EMAIL` | `ShOpkart <orders@yourdomain.com>` (a sender you've verified in Brevo) | `ShOpkart <you@gmail.com>` |

Gmail is fine to start with but has a daily sending limit and is more likely to land in
spam; a service like Brevo with your own domain is better for a real shop.

To test: place a test order and check both inboxes. If nothing arrives, the Render
**Logs** tab shows the error. A failed email never affects the payment or the order.
Running locally without `EMAIL_HOST`, the emails are printed in the terminal instead.

### Your own domain

In the Render service: **Settings → Custom Domains**, add e.g. `shop.example.com` and
follow the DNS instructions. Then add, under **Environment**:

```
ALLOWED_HOSTS=shop.example.com
CSRF_TRUSTED_ORIGINS=https://shop.example.com
SITE_URL=https://shop.example.com
```

Once HTTPS works on the domain, you can turn on HSTS (browsers will then refuse plain
HTTP — only do this when you're sure): `SECURE_HSTS_SECONDS=31536000`.

## What runs where

| Piece | Local (your PC) | Live server |
|---|---|---|
| Settings | `ecommerce/.env` | Host's environment variables |
| Database | `db.sqlite3` | PostgreSQL via `DATABASE_URL` |
| CSS / JS / site images | Django dev server | WhiteNoise (`collectstatic` in `build.sh`) |
| Product images | `ecommerce/media/` | Disk at `MEDIA_ROOT`, or S3-compatible storage |
| Web server | `manage.py runserver` | gunicorn (`start.sh`) |

## Other hosts

Any host works if it can:
- run `bash build.sh` to build and `bash start.sh` to start, from the `ecommerce` folder;
- provide `DATABASE_URL` (PostgreSQL) and the settings in [`ecommerce/.env.example`](ecommerce/.env.example);
- keep uploaded images: **either** a persistent disk (set `MEDIA_ROOT` to a folder on it)
  **or** S3-compatible storage such as AWS S3 or Cloudflare R2 (set the `AWS_*` values).

Without either, images uploaded in the admin disappear on every redeploy.

## Moving existing data

Only the product catalogue is copied to the live site. Accounts and orders in your local
`db.sqlite3` are test data and stay on your PC. To refresh the catalogue file from your
local database before a first deploy:

```
cd ecommerce
python -X utf8 manage.py dumpdata shop.Categories shop.Product --indent 2 -o shop/fixtures/catalog.json
```

(The live site only loads it when its database has no categories yet.)

## Running the tests

```
cd ecommerce
python manage.py test
```
