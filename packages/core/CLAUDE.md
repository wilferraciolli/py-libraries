# wiltech-labs-core

Runtime plumbing: config, the portable `Database`, errors, CORS, health, and the services an app
calls from a Cloudflare Worker (files, email, Web Push, text in the reader's language, spreadsheets,
Turnstile, Queues, Stripe, outbound HTTP). See root
`../../CLAUDE.md` for repo-wide conventions and `../../docs/PYTHON_APP_CONVENTIONS.md`
("Runtime targets", "Database") for the contract.

Ported from `fastapi-template` (`../PythonTutorials/Tutorials/fastapi-template` relative to
this repo's parent), which is the source of truth:

| Here | Origin |
|---|---|
| `config/config.py` | template `src/core/config/config.py`. `_load_dotenv` is public as `load_dotenv(path=None)`; added `get_binding` |
| `database/database.py` | template `src/core/config/database.py`, verbatim apart from: `MIGRATIONS_DIR` is read when `migrations_dir()` runs (not at import), the new `batch()` method, and an injectable `transport` on `D1HttpDatabase`. 1.1.0 (for Crewly) added `execute_returning`, `UniqueConstraintError` from every adapter, `None` bound as JS `null` on D1, one transaction per migration and SQLite foreign keys. 1.1.6 made the binding's `batch()` hand D1 the JS statements behind the Workers Python SDK's wrappers (every batch failed with "This borrowed proxy was automatically destroyed") |
| `errors/errors.py` | `fastapi-ai` `src/core/common/errors.py` (the template has none); added `TooManyRequestsError` (429 + `Retry-After`) |
| `web/cors.py` | `fastapi-ai` `src/core/config/cors.py`; the template builds `CORSMiddleware` at import, which gets no origins in a Worker |
| `web/health.py` | template `src/metrics/status_router.py` as a factory, with optional checks |

New code, not in the template. Each was written while building Crewly (`crewly-api`), which kept a
`TEMPORARY` copy until the release that carried it (see `../../NEXT_STEPS.md`):

| Here | Since | For |
|---|---|---|
| `files/` | 1.1.1 | Documents. `R2BindingFileStore` is tested with a fake bucket, not a real Worker. 1.1.9 added `PrefixedFileStore` (`FILE_STORE_PREFIX`), so apps sharing a bucket (eCards in `wiltech-storage`) each keep to their own folder |
| `database/bulk.py` | 1.1.2 | `insert_statements`: the people import in a few dozen statements |
| `email/` | 1.1.2 | Notifications by email: Resend over HTTPS, since a Worker can't open SMTP |
| `webpush/` | 1.1.3 | Push notifications (RFC 8291 / 8292); matches RFC 8291 Appendix A byte for byte |
| `i18n/` | 1.1.3, Nepali dates 1.1.4 | Greek API text and Nepali employee screens |
| `spreadsheets/xlsx.py`, `spreadsheets/reader.py` | 1.1.3, 1.1.5 | Exports; the payroll layout read from a payroll system's import template |
| `web/turnstile.py` | 1.1.5 | The sign-up form |
| `queues/` | 1.1.7 | Daily jobs fanned out per organisation |
| `payments/` | 1.1.7 | Billing. Stripe over httpx, since Stripe's SDK doesn't run in a Worker |

`http_transport.py` (1.1.6, first on PyPI in 1.1.7) is new too: httpx's own transport needs
sockets, so every outbound request from a Python Worker failed with "SSL is not supported in
Pyodide". Verified under `pywrangler dev` with live RSS feeds.

`d1_http` reads `CF_ACCOUNT_ID` (template). `fastapi-ai` reads `CF_D1_ACCOUNT_ID` and must
rename it when it switches.

## Rules

- Every outbound httpx client is built with `transport=<the injected one> or default_transport()`,
  so it works in a Cloudflare Python Worker without the app passing anything; tests still inject
  an `httpx.MockTransport`.
- Keep it loadable in a Cloudflare Python Worker: `aiosqlite` only behind the `sqlite`
  extra and imported lazily; no native dependencies. The one exception is `cryptography`,
  behind the `webpush` extra and imported only when a push is encrypted or signed: Pyodide
  ships it, so a Worker can load it.
- `batch()` is the only multi-statement write. D1 has no interactive transactions, so don't
  add a `transaction()` context manager.
- D1 allows at most 100 bound parameters per statement. Helpers that build `IN (...)` lists
  must chunk.
