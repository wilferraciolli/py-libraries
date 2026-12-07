# wiltech-labs-core

The runtime plumbing every Wiltech FastAPI app copies into `core/`: config that reads the
Cloudflare Worker env or `.env`, the portable `Database` protocol (SQLite locally, D1 in a
Worker, D1 over HTTP anywhere else), the `AppError` family, per-request CORS and a health
router; and the services an app calls from a Worker: file storage, email, Web Push, text in the
reader's language, Excel workbooks, Turnstile, Queues, Stripe, and an httpx transport over the
Worker's `fetch()`. See
[`docs/PYTHON_APP_CONVENTIONS.md`](https://github.com/wilferraciolli/py-libraries/blob/main/docs/PYTHON_APP_CONVENTIONS.md).

Pure Python. `aiosqlite` is an extra, so a Cloudflare Worker (D1 only) installs nothing it
can't load. So is `cryptography`, for Web Push (`webpush`), which Pyodide ships for Workers.

## Install

```bash
uv add "wiltech-labs-core[sqlite]"   # apps that run locally / in Docker on SQLite (all of them)
uv add wiltech-labs-core             # a Worker-only service that never touches SQLite
uv add "wiltech-labs-core[sqlite,webpush]"  # also sends Web Push (needs `cryptography`, which Pyodide ships)
```

## Usage

```python
# main.py
from fastapi import FastAPI

from wiltech_labs_core import EnvCORSMiddleware, database_check, health_router, register_error_handlers

app = FastAPI(title="My API")
register_error_handlers(app)          # AppError subclasses -> {"detail": ...} + status
app.add_middleware(EnvCORSMiddleware) # CORS_ORIGINS read per request (works in Workers)
app.include_router(health_router({"db": database_check}), prefix="/api")
```

```python
# todos/todo_router.py
from fastapi import Depends, Request

from wiltech_labs_core import Database, get_database


def get_todo_service(request: Request) -> TodoService:
    return TodoService(TodoRepository(get_database(request)))
```

```python
# todos/todo_service.py
from wiltech_labs_core import NotFoundError


async def get(self, todo_id: str) -> TodoDTO:
    todo = await self.repository.find(todo_id)
    if todo is None:
        raise NotFoundError("Todo not found")      # -> 404 {"detail": "Todo not found"}
```

```python
# a write that must change two tables together (D1 has no interactive transactions)
await db.batch([
    ("UPDATE users SET role_ids = ? WHERE id = ?", (roles, user_id)),
    ("INSERT INTO audit_events (id, action, resource_id) VALUES (?, ?, ?)", (event_id, "user.roles", user_id)),
])
```

## Configuration

| Variable | Used by | Default |
|---|---|---|
| `DATABASE_MODE` | `get_database` | `d1_binding` if `env.DB` exists, else `sqlite` |
| `DATABASE_PATH` | sqlite | `./local.db` |
| `MIGRATIONS_DIR` | sqlite migrations | `./migrations` (relative to the working directory) |
| `CF_ACCOUNT_ID`, `CF_D1_DATABASE_ID`, `CF_D1_API_TOKEN` | d1_http | — |
| `CORS_ORIGINS` | `EnvCORSMiddleware` | none (comma-separated) |
| `FILE_STORE_MODE` | `get_file_store` | `r2_binding` if the binding exists, else `local` |
| `FILE_STORE_BINDING` | r2_binding | `FILES` (the R2 bucket binding's name in `wrangler.jsonc`) |
| `FILES_DIR` | local | `./files` |
| `FILE_STORE_PREFIX` | both modes: the app's folder in a store several apps share (`e-cards`) | none: keys as they are |
| `EMAIL_MODE` | `get_email_sender` | `log` (`resend` sends) |
| `RESEND_API_KEY` | resend (a secret: `npx wrangler secret put RESEND_API_KEY`) | — |
| `EMAIL_FROM`, `EMAIL_FROM_NAME` | resend: the sender, on a domain verified at Resend | —, none |
| `PUSH_MODE` | `get_push_sender` | `log` (`webpush` sends) |
| `VAPID_PUBLIC_KEY` | both modes: the key browsers subscribe with (`generate_vapid_keys()`, once) | none: push isn't offered |
| `VAPID_PRIVATE_KEY` | webpush (a secret: `npx wrangler secret put VAPID_PRIVATE_KEY`) | — |
| `VAPID_SUBJECT` | webpush: a contact for the push services, `mailto:` or `https:` | — |
| `TURNSTILE_SECRET_KEY` | `get_turnstile` (a secret: the Turnstile widget's secret key) | none: every form passes |
| `STRIPE_SECRET_KEY` | `get_stripe` (a secret: Stripe's `sk_live_...` or `sk_test_...`) | none: `get_stripe` is None, nothing to buy |

Values come from the Worker env (`wrangler.jsonc` vars and secrets) first, then the process
environment. `.env` in the working directory is loaded into the process environment on
import, without overriding anything already set.

## Public API

| Name | What it is |
|---|---|
| `get_config(request, key, default=None)` | Config from the Worker env, else `os.environ` |
| `get_binding(request, name)` | A Cloudflare binding (`env.DB`, `env.AI`, `env.BUCKET`…) or `None` outside a Worker |
| `load_dotenv(path=None)` | Load `.env` (runs once on import) |
| `Database` | Protocol: `fetch_all`, `fetch_one`, `execute`, `execute_returning`, `batch` |
| `SQLiteDatabase`, `D1BindingDatabase`, `D1HttpDatabase` | The three adapters (SQLite turns on foreign keys; D1 binds `None` as `null` and returns rows as dicts) |
| `UniqueConstraintError` | Raised by every adapter when a UNIQUE constraint or index fails; repositories turn it into their own `ConflictError` |
| `get_database(request)` | Chooses an adapter from `DATABASE_MODE` / bindings |
| `Statement` | `tuple[str, tuple]`, one item of `batch` |
| `insert_statements(table, columns, rows, max_params=100)`, `D1_MAX_PARAMS` | Multi-row `INSERT`s for `batch`, chunked so none binds more than D1's 100 parameters: a bulk import in a few dozen statements |
| `migrations_dir()` | The migrations folder, or a `RuntimeError` if it's missing |
| `FileStore` | Protocol: `put(key, data, content_type)`, `get(key) -> StoredFile \| None`, `delete(key)` |
| `LocalFileStore(root)`, `R2BindingFileStore(bucket)` | A folder (content type kept beside each file), and a Worker's R2 bucket binding |
| `get_file_store(request)` | Chooses a store from `FILE_STORE_MODE` / bindings, kept to `FILE_STORE_PREFIX`'s folder when set |
| `PrefixedFileStore(store, prefix)` | Another store kept to one folder: every key goes under `<prefix>/`, and none can reach outside it |
| `StoredFile`, `check_key(key)`, `DEFAULT_CONTENT_TYPE` | A file read back (`key`, `data`, `content_type`, `size`; `application/octet-stream` when none was given); keys are slash-separated `[A-Za-z0-9._-]` segments, never `..`, so a user's file name never becomes a path |
| `EmailMessage(to, subject, html, text, reply_to=None, tags={}, idempotency_key=None)` | One email; `text` for clients that don't show HTML |
| `EmailSender` | Protocol: `send(message)`, raising `UpstreamError` if the provider refuses it |
| `get_email_sender(connection)` | Chooses a sender from `EMAIL_MODE`; `connection` is the request, or a cron job's object with a `scope` holding the Worker `env` |
| `ResendEmailSender(api_key, sender, transport=None)`, `LoggingEmailSender`, `MemoryEmailSender` | Resend's HTTP API; a log; a list (`sent`) for tests. `sender_address(address, name)` makes `Name <address>` |
| `PushSubscription(endpoint, p256dh, auth)`, `PushMessage(data, ttl_seconds=86400, urgency="normal", topic=None)` | What a browser's `PushSubscription.toJSON()` gives; a message, its `data` sent as JSON (at most `MAX_PUSH_PAYLOAD_BYTES`, 3993 bytes) |
| `PushSender`, `PushResult` | Protocol: `public_key` (the VAPID key to subscribe with, or `None`) and `send(subscription, message)`, returning `DELIVERED`, or `GONE` when the subscription has ended (forget it); `UpstreamError` when refused |
| `get_push_sender(connection)` | Chooses a sender from `PUSH_MODE`, as `get_email_sender` does |
| `WebPushSender(keys, subject, transport=None)`, `LoggingPushSender(public_key=None)`, `MemoryPushSender()` | RFC 8291 encryption and RFC 8292 VAPID, one POST per device; a log; a list (`sent`, and `gone` endpoints) for tests |
| `VapidKeys(public_key, private_key)`, `generate_vapid_keys()`, `vapid_authorization(endpoint, keys, subject, now=None)`, `read_vapid_authorization(header, public_key)` | The app's key pair (checked to be one); the `Authorization` header a push service wants; its claims, once verified (tests) |
| `is_push_service(endpoint)`, `PUSH_SERVICE_HOSTS` | Whether an endpoint is at Chrome's, Firefox's, Safari's or Edge's push service: refuse any other, so a user can't make the app POST anywhere |
| `encrypt_push_payload(payload, p256dh, auth)`, `decrypt_push_payload(body, private_key, auth)`, `new_browser_keys()`, `BrowserKeys.read(body)` | The `aes128gcm` body (RFC 8291); reading it as the browser would, for tests |
| `AppError`, `NotFoundError` (404), `ForbiddenError` (403), `ConflictError` (409), `InvalidInputError` (422), `TooManyRequestsError` (429 + `Retry-After`), `UpstreamError` (502), `NotConfiguredError` (503) | Business errors services raise |
| `register_error_handlers(app)` | Maps `AppError` to its status code |
| `EnvCORSMiddleware(app, default_origins="")`, `allowed_origins(scope, default="")` | CORS with origins read per request (fallback `default_origins`); unhandled errors still get CORS headers |
| `health_router(checks=None, prefix="/health")`, `HealthCheck`, `database_check` | `GET /health`; 503 if any check fails |
| `default_transport()`, `WorkersFetchTransport`, `in_worker()` | The httpx transport for a Python Worker (each request through the runtime's `fetch()`), or `None` anywhere else so httpx keeps its own; whether the code is running in a Worker |
| `get_queue(request, binding="JOBS")`, `QueueBinding`, `InlineQueue`, `queued_messages(batch)`, `QueuedMessage`, `Queue`, `MAX_BATCH` | Cloudflare Queues: send a message per unit of work (at most 100 a call) and consume each in its own Worker invocation; None without the binding, so the app works in place; `InlineQueue` for tests |
| `get_stripe(request)`, `StripeClient`, `StripeError`, `verify_stripe_event`, `StripeSignatureError`, `sign_stripe_payload`, `form_encode`, `STRIPE_API_URL` | Stripe for an app selling a subscription, over httpx (it runs in a Worker): a hosted checkout, the customer portal, prices with their tiers, a subscription's quantities; a webhook trusted only with a fresh signature |
| `get_turnstile(request)`, `Turnstile`, `CloudflareTurnstile`, `OpenTurnstile`, `TurnstileResult`, `client_ip(request)`, `TURNSTILE_VERIFY_URL` | Whether a form was sent by a person: Cloudflare Turnstile's siteverify with `TURNSTILE_SECRET_KEY`, failing closed; without it every form passes |
| `t(template, **values)`, `Text(template, **values)`, `N_(sentence)`, `labels(mapping)` → `Labels` | A sentence in the request's language now; one kept to render later (`render(language)`); a constant marked for translation where it's shown; a fixed mapping whose labels are translated when read |
| `add_translations(language, entries)`, `translate(sentence, language=None)`, `render(template, values, language=None)`, `catalogue(language)`, `supported_languages()`, `clear_translations()` | Catalogues: English sentence → translation, per language tag (`el-CY`); a missing entry stays English |
| `xlsx_bytes(sheets)`, `Sheet(name, header, rows)`, `XLSX_MEDIA_TYPE` | An Excel workbook from rows, standard library only (runs in a Worker): numbers, dates and booleans typed, text never a formula, a bold, frozen header with filters |
| `read_xlsx(data, max_rows=None)` | The first sheet of a workbook someone sent (an import template) as rows of text, standard library only; `ValueError` for anything that isn't one |
| `format_date(value, pattern, language=None)`, `add_date_names(language, short_days, days, short_months, months)`, `Translated` | `strftime` with the language's day and month names (Greek and Nepali built in; `add_date_names` adds another's), and `%-d` on every platform; a Pydantic `str` field that shows a built-in English value in the reader's language until someone renames it (response models only) |
| `current_language()`, `use_language(language)`, `negotiate_language(header, supported=None)`, `DEFAULT_LANGUAGE` | The language being served (`en-GB` outside a request); a block rendered in another (an email to one recipient); the best supported language for an `Accept-Language` header |
| `register_translations(app, supported=None)`, `LanguageMiddleware`, `handle_validation_error`, `validation_message`, `add_validation_messages`, `VALIDATION_MESSAGES` | Each request served in its `Accept-Language` (answered with `Content-Language`), and Pydantic's 422 messages in it: Greek built in, by error type |

### Guarded writes with `execute_returning`

D1 has no interactive transactions, so a state change that must not race is one statement, and
whether a row comes back says whether it won:

```python
row = await db.execute_returning(
    "UPDATE time_entries SET clock_out_at = ? WHERE id = ? AND clock_out_at IS NULL RETURNING id",
    (now, entry_id),
)
if row is None:
    raise ConflictError("You're not clocked in")
```

Each migration runs in one transaction with its `schema_migrations` row, so a migration that fails
half-way leaves nothing behind.

### Files

```python
from wiltech_labs_core import get_file_store

store = get_file_store(request)
await store.put(f"documents/{org_id}/{document_id}", data, "application/pdf")
found = await store.get(f"documents/{org_id}/{document_id}")  # StoredFile or None
```

Keys are the app's own; keep the user's file name in the database. Files are held in memory
whole: fine for documents and images, not for video. On Cloudflare add an R2 bucket binding
(`"r2_buckets": [{"binding": "FILES", "bucket_name": "..."}]`); locally files land in `FILES_DIR`.

Several apps can share one bucket, each in its own folder: set `FILE_STORE_PREFIX` (`e-cards`) in
the app's `wrangler.jsonc` vars. The app keeps writing its short keys (`media/<id>.png`, what it
saves in its database) and the store puts them under `e-cards/`. A key can't hold `..` or start
with `/`, so the app can't read, write or delete another app's files. Cloudflare can't enforce
this: a binding opens the whole bucket. Set the prefix before the first upload, since files saved
without it stay outside the folder.

### Email

```python
from wiltech_labs_core import EmailMessage, get_email_sender

sender = get_email_sender(request)
await sender.send(EmailMessage(
    to=("eleni@example.com",), subject="Approve a time correction", html=html, text=text,
    idempotency_key=f"notification-{notification_id}",  # a retry sends it once
))
```

A Worker can't open SMTP connections, so the real sender is one HTTPS request to Resend. Until
`EMAIL_MODE=resend` and a key are set, messages are only logged. Send from a job or an outbox,
not inside the request that caused the email: a slow provider then never slows a page.

### Web Push

```python
from wiltech_labs_core import PushMessage, PushResult, PushSubscription, get_push_sender, is_push_service

sender = get_push_sender(request)
sender.public_key  # give it to the browser: pushManager.subscribe({applicationServerKey: ...})

# The browser's subscription (refuse it unless is_push_service(endpoint)), then later, from a job:
result = await sender.send(PushSubscription(endpoint, p256dh, auth), PushMessage(
    {"notification": {"title": "Your shifts changed", "body": "Mon 26 Oct 07:00 to 15:00"}},
))
if result == PushResult.GONE:
    ...  # the browser unsubscribed: delete the subscription
```

Make the key pair once with `generate_vapid_keys()` and keep it: a new pair leaves every
subscription unusable. Until `PUSH_MODE=webpush`, messages are only logged. As with email, send
from a job or an outbox: one request per device, and a slow push service never slows a page.
`cryptography` is imported only when a message is encrypted or signed (the `webpush` extra).

### Turnstile

```python
from wiltech_labs_core import client_ip, get_turnstile

result = await get_turnstile(request).verify(body.turnstile_token, client_ip(request), action="sign-up")
if not result.success:
    raise InvalidInputError(t("Show you're a person: try the check again"))
```

The page shows Turnstile's widget (with `data-action` if the check passes `action`) and sends the
token it hands over with the form. A token is good once, for five minutes. Without
`TURNSTILE_SECRET_KEY` the check is `OpenTurnstile`, which passes everything, so a laptop and the
tests need no widget; `enabled` says which, for a page that shows the widget only when it counts.

### Queues

```python
from wiltech_labs_core import get_queue, queued_messages

queue = get_queue(request)  # the Worker's env.JOBS Queue binding, or None: do the work in place
if queue is not None:
    await queue.send_batch([{"organisation_id": org} for org in organisations])  # 100 a call

# the Worker's consumer, wrangler.jsonc `queues.consumers`
async def queue(self, batch, env=None, ctx=None):
    for message in queued_messages(batch):
        try:
            await run_for(message.body["organisation_id"])
            message.ack()
        except Exception:
            message.retry()
```

Each message is its own invocation when the consumer's `max_batch_size` is 1, with its own time and
query limits: how a daily job grows past one cron run. `InlineQueue` keeps what is sent for a test
to `drain()` into the same consumer.

### Stripe

```python
from wiltech_labs_core import StripeSignatureError, get_stripe, verify_stripe_event

stripe = get_stripe(request)  # None without STRIPE_SECRET_KEY: offer nothing to buy
session = await stripe.create_checkout_session(
    customer=customer_id, line_items=[{"price": price_id, "quantity": 18}],
    success_url=f"{app_url}/billing?done=1", cancel_url=f"{app_url}/billing",
    client_reference_id=organisation_id, subscription_metadata={"organisation_id": organisation_id},
)
# send the person to session["url"]; later, on the 1st:
await stripe.set_quantities(subscription_id, {price_id: active_people})  # from the next invoice

# the webhook route: the raw body, the header, the endpoint's secret
event = verify_stripe_event(await request.body(), request.headers.get("Stripe-Signature"), webhook_secret)
```

Prices live in Stripe, not in code: an app maps its keys to Stripe's price ids in its configuration.
Payment methods are the ones turned on in Stripe's dashboard (card, SEPA Direct Debit). A refusal is a
`StripeError` with Stripe's message, status and code (status 0: Stripe couldn't be reached). A webhook
older than five minutes, or not signed with the secret, is a `StripeSignatureError`. In tests,
`StripeClient(key, transport=httpx.MockTransport(...))` answers for Stripe and
`sign_stripe_payload(payload, secret)` signs an event as Stripe would.

### Text in the reader's language

```python
from wiltech_labs_core import N_, Text, add_translations, labels, register_translations, t, use_language

add_translations("el-CY", {
    "Todo not found": "Η εργασία δεν βρέθηκε",
    "{name} asked for leave from {start:%d/%m/%Y}": "{name} ζήτησε άδεια από {start:%d/%m/%Y}",
})
register_translations(app)                       # Accept-Language → current_language(); 422s in it

raise NotFoundError(t("Todo not found"))         # 404 {"detail": "Η εργασία δεν βρέθηκε"} for el-CY
title = Text("{name} asked for leave from {start:%d/%m/%Y}", name=name, start=start)
title.render("el-CY")                            # later, in the recipient's language
STATUS_LABELS = labels({"APPROVED": "Approved"})  # translated each time it's read
```

The English sentence is the key, so the code reads as it always did and a sentence nobody has
translated yet stays English. Placeholders are `str.format` fields, format specs included; the
translation uses the same names. A validator's `ValueError(t("..."))` reaches the 422 in the
request's language, without Pydantic's "Value error, " in front.

### `batch` atomicity

| Adapter | Atomic? |
|---|---|
| `SQLiteDatabase` | Yes, one transaction |
| `D1BindingDatabase` | Yes, D1 `batch()` |
| `D1HttpDatabase` | **No**: one request per statement, in order |

### Outbound HTTP in a Worker

httpx's normal transport opens sockets, which Pyodide can't do, so in a
Cloudflare Python Worker every request fails with "SSL is not supported in
Pyodide". Pass `default_transport()` to the client:

```python
from wiltech_labs_core import default_transport

async with httpx.AsyncClient(transport=default_transport()) as client:
    ...
```

Inside a Worker it returns `WorkersFetchTransport`, which sends each request
through the runtime's `fetch()`. Timeouts, redirects (`follow_redirects`),
streaming and httpx's error types all behave the same. Everywhere else it
returns `None`, so uvicorn, Docker and tests keep httpx's own transport.
`in_worker()` tells you which one you're in.

From 1.1.8 the package's own clients (Resend, Web Push, Turnstile, Stripe, D1 over HTTP), and those
in `wiltech-labs-auth` 1.0.3 and `wiltech-labs-ai` 1.0.3, use it on their own: an app passes a
`transport` only in tests.

## Development

```bash
uv run --package wiltech-labs-core pytest packages/core
```

## Publishing

Publish **before** `wiltech-labs-auth` and `wiltech-labs-ai`, which depend on it.

```bash
cd packages/core

# 1. Test, bump, build
uv run pytest
uv version --bump patch                 # or minor / major; skip for the first 0.1.0
rm -rf ../../dist && uv build           # -> ../../dist/

# 2. TestPyPI (optional rehearsal), using a token from test.pypi.org
read -rsp "TestPyPI token: " UV_PUBLISH_TOKEN && export UV_PUBLISH_TOKEN && echo
uv publish --index testpypi ../../dist/*
unset UV_PUBLISH_TOKEN

# 3. PyPI (the real thing), using a token from pypi.org
read -rsp "PyPI token: " UV_PUBLISH_TOKEN && export UV_PUBLISH_TOKEN && echo
uv publish ../../dist/*
unset UV_PUBLISH_TOKEN

# 4. Commit and tag
git commit -am "wiltech-labs-core <version>"
git tag core-v<version> && git push && git push --tags
```

A version number can only be uploaded once to each site. To retry after a fix, bump the
version and rebuild.
