# Next steps

Roadmap for pulling the shared code out of the FastAPI apps. `fastapi-template`
is the master; other apps are brought in line with it later.

## Done

- [x] `wiltech-labs-rest` 0.1.0 — `ApiResponse`, `API_PREFIX`, `Link`, `LinkedResource`,
      `FieldMetadata`, `EmbeddedRef`, `choice_field`, `Message`, `MessageType`,
      `format_utc_datetime`. Tests pin the JSON shape.
- [x] Published 0.1.0 to TestPyPI and PyPI (2026-10-02).
- [x] `fastapi-template` uses it from PyPI: `core/common/` deleted, imports switched, both
      `_choice_field` copies replaced with `choice_field`. Smoke-tested every envelope endpoint.
- [x] `wiltech-labs-rest` 0.2.0 (never published) — `FieldMetadata.maxLength/maxItems/
      min/max/default`, `NoMetadata`, `as_utc`, `UtcDateTime`, for `fastapi-ai`.
- [x] Published **1.0.0** to PyPI (2026-10-02) — 0.2.0's contents, first stable release.
      `fastapi-template` now requires `wiltech-labs-rest>=1.0.0`; smoke test re-run.
- [x] `wiltech-labs-rest` 1.0.1 published (2026-10-02) — `insurly-api`'s
      `core/common/` extras: `MetadataBase`, `read_only`, `mandatory`, `UtcTimestamp`
      (its serializing `UtcDateTime`), `Money`, `money`, `BlankAsNone`, `EmptyIfNone`,
      `utc_now`, `to_db_datetime`, `to_db_date`; plus `resource-management-api`'s
      `CamelModel`, as `CamelModel` / `CamelLinkedResource` / `CamelMetadataBase`.
- [x] `insurly-api` switched: `core/common/` deleted, everything imported from
      `wiltech_labs_rest`. Responses verified identical on 19 endpoints; Worker
      dry-run bundles the package. Locked to 1.0.1.
- [x] `resource-management-api` switched: `core/common/` deleted, everything imported
      from `wiltech_labs_rest`. Locked to 1.0.1.
- [x] `wiltech-labs-core`, `wiltech-labs-auth`, `wiltech-labs-ai` 0.1.0 built (in
      PythonTutorials' `libraries/` staging area, moved here). First published as **1.0.1**
      (2026-10-13).
      `fastapi-template` already imports core + auth (verified against the local packages).

- [x] **`wiltech-labs-ai` 1.0.2** published (2026-11-12): provider fallback (`get_fallback_ai`,
      `FallbackAI`, `FallbackReply`, `AI_PROVIDERS`), `NotConfiguredError` (503) for a missing
      key, `UpstreamError` (502) from `AiHttpAdapter`, chat options passed on.
      `ai-content-generator-api` uses it from PyPI; its `TEMPORARY` copy is deleted. Checked
      against real Groq and Workers AI answers through that app.

## Next

- [x] **`wiltech-labs-core` 1.1.7** published (2026-12-06):
      `wiltech_labs_core.payments`: Stripe over httpx, so it runs in a Worker (Stripe's SDK
      doesn't). `get_stripe(request)` with `STRIPE_SECRET_KEY` (None without), `StripeClient`
      (`create_customer`, `create_checkout_session` for a subscription, `create_portal_session`,
      `get_price` with its tiers, `get_subscription`, `set_quantities` without proration),
      `verify_stripe_event` for webhooks (`Stripe-Signature`, five minutes' tolerance),
      `sign_stripe_payload` for tests, `form_encode`. For Crewly's billing (build plan 3.4;
      `TEMPORARY` copy in `crewly-api/src/core/stripe_client.py`). 7 tests.
      Also `wiltech_labs_core.queues`: `get_queue(request, binding="JOBS")` (a Worker Queue binding,
      or None), `QueueBinding.send_batch` (100 messages a call), `InlineQueue` for tests,
      `queued_messages(batch)` for a consumer. For Crewly's daily jobs fanned out per organisation
      (build plan 3.6; `TEMPORARY` copy in `crewly-api/src/core/queue_client.py`). 4 tests.
      Also carries 1.1.6, which was never published on its own: the D1 binding's `batch()` hands
      D1 the JS statements behind the Workers Python SDK's wrappers (every batch failed with "This
      borrowed proxy was automatically destroyed"), and `default_transport()` /
      `WorkersFetchTransport` / `in_worker()`, httpx over the Worker's `fetch()` (outbound calls
      failed with "SSL is not supported in Pyodide"), verified under `pywrangler dev`. Tagged
      `core-v1.1.7`, the first core tag.

- [x] **`wiltech-labs-core` 1.1.8**, **`wiltech-labs-auth` 1.0.3** and **`wiltech-labs-ai` 1.0.3**
      published (2026-12-06, tagged): every outbound httpx client in the three
      packages uses `transport or default_transport()`, so it reaches the network through the
      Worker's `fetch()` without the app passing a transport. Before, `get_email_sender`,
      `get_push_sender`, `get_turnstile`, `get_stripe`, auth's JWKS fetch and `ClerkInviter`, and
      ai's Groq / Workers AI REST / embeddings / Vectorize / Qdrant clients used httpx's socket
      transport and failed in a Python Worker with "SSL is not supported in Pyodide". Outside a
      Worker nothing changes. auth and ai now require `wiltech-labs-core>=1.1.7` (the first with
      `default_transport`). One test per package fakes a Worker's `fetch()`. Under `pywrangler
      dev`, `fastapi-template`'s Clerk JWKS fetch now works: a token with an unknown `kid` gets
      401, which needs the JWKS downloaded twice, where a failed fetch would be 503.

- [x] Apps moved onto core 1.1.8 / auth 1.0.3 / ai 1.0.3 (2026-12-06, minimums raised and
      re-locked, not committed in the apps' repos): `fastapi-template`, `fastapi-ai`,
      `ai-content-generator-api` (45 tests pass) and `crewly-api` (also `pylock.toml`; its 6
      failing tests fail the same on core 1.1.5, so they come from work in progress there).
      `counterly-api` and `jobly-api` have no `uv.lock`: minimums raised only. `fastapi-ai`'s
      `test_a_deleted_user_drops_out_of_the_tags` fails since core 1.1.0 turned on SQLite foreign
      keys: it deletes a user that other rows still reference, which D1 refuses too.

- [x] **`wiltech-labs-core` 1.1.5** published (2026-11-25):
      `read_xlsx(data, max_rows=None)`, the first sheet of a workbook someone sends, as rows of text
      (shared strings, rich text, inline strings, gaps), standard library only, so it runs in a
      Worker. For Crewly's payroll layout read from a payroll system's own import template (build
      plan 2.4). 2 tests.
      And `get_turnstile(request)`: Cloudflare Turnstile's siteverify with
      `TURNSTILE_SECRET_KEY` (fails closed; `action` checked when given), `OpenTurnstile` without
      it, and `client_ip(request)` (`CF-Connecting-IP`). For Crewly's sign-up form (build plan 3.1).
      7 tests. Crewly requires `wiltech-labs-core[sqlite,webpush]>=1.1.5` (also in its Worker
      `pylock.toml`); its two `TEMPORARY` copies are deleted.

- [x] **`wiltech-labs-core` 1.1.4** published (2026-11-24): Nepali day and month names built into
      `format_date` (CLDR's, Gregorian), beside the Greek, and `add_date_names(language,
      short_days, days, short_months, months)` for any other language. Crewly requires it for its
      Nepali employee screens (build plan 2.6). 1 test.

- [x] **`wiltech-labs-core` 1.1.3** published (2026-11-24). Crewly requires
      `wiltech-labs-core[sqlite,webpush]>=1.1.3` and its three `TEMPORARY` copies are deleted. Text
      in the reader's language (`wiltech_labs_core.i18n`). Catalogues of English sentence →
      translation per language tag (`add_translations`); `t()` renders in the request's language,
      `Text` keeps a sentence and its values to render later (a notification, in the recipient's
      language), `N_()` marks a constant, `labels()` translates a fixed mapping when read;
      `register_translations(app)` adds `LanguageMiddleware` (pure ASGI: `Accept-Language` →
      `current_language()`, answered with `Content-Language`) and a 422 handler giving Pydantic's
      messages in that language (Greek built in, by error type); `format_date` (the language's
      day and month names, also in a `t()` field such as `{day:%a %d %b}`) and `Translated` (a
      response field showing a built-in English value translated). 15 tests. Also Excel workbooks
      (`wiltech_labs_core.spreadsheets`: `xlsx_bytes`, `Sheet`; zipfile and XML only, checked with
      openpyxl), for Crewly's exports (build plan 2.10; `TEMPORARY` copy in
      `crewly-api/src/core/spreadsheets/`). 3 tests. Also Web Push (`wiltech_labs_core.webpush`,
      added 2026-11-24 behind a new `webpush` extra, `cryptography`, imported lazily):
      `get_push_sender` from `PUSH_MODE` (`log` by default, or `webpush` with `VAPID_PUBLIC_KEY`,
      `VAPID_PRIVATE_KEY`, `VAPID_SUBJECT`), `WebPushSender` (RFC 8291 `aes128gcm` encryption, RFC
      8292 VAPID ES256, one POST per device; 404/410 is `PushResult.GONE`), `is_push_service`
      (Chrome, Firefox, Safari and Edge only), `generate_vapid_keys`, `PushSubscription.check()`,
      and test helpers (`MemoryPushSender`, `new_browser_keys`, `read_vapid_authorization`). The
      encryption matches RFC 8291 Appendix A byte for byte. 13 tests. For Crewly's push notifications (build plan
      2.5; `TEMPORARY` copy in `crewly-api/src/core/webpush/`). Needed by Crewly's Greek
      API text (build plan 2.9), which keeps a `TEMPORARY` copy in `crewly-api/src/core/i18n/`
      until this is on PyPI.

- [x] **`wiltech-labs-core` 1.1.2** published (2026-11-21): email.
      `EmailMessage`, the `EmailSender` protocol, `get_email_sender(connection)` choosing from
      `EMAIL_MODE` (`log`, the default, or `resend`: `RESEND_API_KEY`, `EMAIL_FROM`,
      `EMAIL_FROM_NAME`), `ResendEmailSender` (one HTTPS call, so it works in a Worker; an
      `idempotency_key` makes retries safe; a refusal or timeout is `UpstreamError`),
      `LoggingEmailSender` and `MemoryEmailSender` (tests). Crewly uses it from PyPI (also in its
      Worker `pylock.toml`); its `TEMPORARY` copy is deleted. Insurly's
      `notifications/email_sender.py` can move onto it next. Also `insert_statements(table,
      columns, rows)`: multi-row `INSERT`s for `batch()`, each within D1's 100 bound parameters
      (`D1_MAX_PARAMS`), so Crewly's people import is a few dozen statements, not hundreds
      (its copy is deleted too). 8 tests; auth and ai still pass.

- [x] **`wiltech-labs-organization` 1.0.0** published (2026-11-15): an organisation's structure. `OrgStructure` checks where a node may sit before an app saves
      it (`check_add`, `check_move`; `problems`/`check` for a whole structure): one `ORG` at the
      top; `ORG_ENTITY` under the org or a department, never inside another entity; `DEPARTMENT`
      under the org, an entity or a department, any depth; `JOB` under a department only.
      `OrgNode`/`OrgOccupancy` are the chart's items in `@wiltech-labs/ngx-organization` 1.0.1's
      shape (camelCase; a person in a job is an occupancy on the job, not a node);
      `org_chart_nodes` attaches who holds each job on a date. Crewly's org chart uses it from
      PyPI (also in its Worker `pylock.toml`); its `TEMPORARY` copy is deleted. 31 tests.

- [x] **`wiltech-labs-holidays` 1.0.0** published (2026-10-23): a locale (`el-CY`) in,
      `PublicHoliday` items (`date`, `name`, `category`, `country`) out, on the `holidays`
      package; `holidays_router()` behind the `router` extra. Counterpart:
      `@wiltech-labs/ngx-calendar` 1.0.3's `holidays` input. Crewly depends on it (its copy is
      gone). Still unverified in a Python Worker (pure Python, should bundle).

- [x] **`wiltech-labs-core` 1.1.0** published (2026-10-19), drafted for Crewly:
      `Database.execute_returning` on every adapter; `UniqueConstraintError` mapped by every
      adapter (also from `batch`); D1 binding sends `None` as JS `null` (Pyodide's default
      `undefined` is rejected by D1) and converts result rows to dicts; each SQLite migration
      runs in one transaction with its bookkeeping row; SQLite turns on `PRAGMA foreign_keys`
      (D1 enforces foreign keys already, so local runs now match: check other apps' local data).
      Then `crewly-api` deletes its `core/config/database.py` shim and imports from here.
- [x] **`wiltech-labs-core` 1.1.1** published (2026-11-05): portable
      file storage, `FileStore` with `LocalFileStore` (a folder) and `R2BindingFileStore` (a
      Worker's R2 bucket binding), chosen by `get_file_store(request)` (`FILE_STORE_MODE`,
      `FILE_STORE_BINDING`, `FILES_DIR`); keys checked so a user's file name never becomes a path.
      Needed by Crewly's documents (02·2d), which keeps a `TEMPORARY` copy in
      `crewly-api/src/core/files/` until it moves onto 1.1.1. The R2 adapter is unverified in a real
      Worker (written against the R2 binding API, tested with a fake bucket).
- [x] **`wiltech-labs-auth` 1.0.2** published (2026-11-05): Clerk
      invitations, `get_inviter(request)` giving a `ClerkInviter` (`POST /v1/invitations` with
      `notify` and `ignore_existing`, `CLERK_SECRET_KEY`) or, without a key, a `ManualInviter` that
      sends nothing; `InvitationError` carries Clerk's message. Needed by Crewly's pre-boarding
      (03·3b), which keeps a `TEMPORARY` copy in `crewly-api/src/core/invitations/` until it moves onto
      1.0.2. Tested with `httpx.MockTransport`, not yet against Clerk itself.
- [ ] `wiltech-labs-auth`: the module-level `asyncio.Lock` around the JWKS fetch is still there
      (`insurly-api` dropped it because it hung Cloudflare Workers, see Known drift). Decide
      before Crewly runs on Workers.

- [x] Published in dependency order, core → auth → ai, as 1.0.1 (2026-10-13). Untagged: the
      only tags are `rest-v1.0.0` and `core-v1.1.7`.
- [x] `fastapi-template`'s `uv.lock` locks core 1.1.8 and auth 1.0.3 (2026-12-06); it had only
      `wiltech-labs-rest` 1.0.0, so the Dockerfile's `uv sync --frozen` installed the old set.
- [ ] Switch `fastapi-ai` to core/auth/ai: delete `src/core/config/*`, `core/common/errors.py`,
      `metrics/status_router.py`, `core/security/*`, `core/ai/*`, `assistant/tools/tool.py`
      and the loop in `assistant_service.py`; import from the packages instead. Check the
      differences listed under *Known drift* first.
- [ ] Verify in a real Python Worker (`pywrangler dev`): the D1 binding `batch()` (uses
      `pyodide.ffi.to_js`; 1.1.7 fixes the "borrowed proxy" failure found there) and bundling
      of the three packages. Bundling of core + auth is checked (`fastapi-template`, 2026-12-06);
      `batch()` and ai are not.
- [ ] Verify `VectorizeVectorStore` and `QdrantVectorStore` against live services (tests
      only check the documented REST request shapes with `httpx.MockTransport`).
- [ ] Switch `fastapi-ai` to `wiltech-labs-rest>=1.0.0` (keeps `core/common/errors.py`,
      which depends on FastAPI).
- [ ] Add `maxLength` / `maxItems` / `min` / `max` / `default` to `ApiFieldMetadata` in
      `@wiltech-labs/ngx-api-client` so the Angular side can read them.
- [ ] Check `fastapi-template` under Docker and `uv run pywrangler dev` (Cloudflare bundling
      of the PyPI package) — only the uvicorn/TestClient path has been verified so far.
- [x] `docs/PYTHON_APP_CONVENTIONS.md` points at the packages instead of app-local `core/`
      files. It is a copy of `ai-conventions/python/PYTHON_APP_CONVENTIONS.md`, the source of
      truth, which had already made that change; synced 2026-12-06. Edit it there, then copy it
      here.

## Later candidates (from the template's `core/`)

- [x] Config: `get_config(request, key)` + `.env` loader (wiltech-labs-core).
- [x] Database: `Database` protocol, `SQLiteDatabase` + migration runner, `D1BindingDatabase`,
      `D1HttpDatabase`, `get_database` (SQLite behind an extra, lazy import) (wiltech-labs-core).
- [x] Security: Clerk JWT verification (`get_authenticated_user`), `Caller`, `require_admin`,
      with a pluggable caller lookup (wiltech-labs-auth).
- [ ] Link helpers to cut the `f"{API_PREFIX}/…"` + `Link(...)` repetition in services.
- [x] App wiring: CORS, `/api` prefix, `/health` router (wiltech-labs-core).
- [ ] Region settings (`shared/settings/region`) as its own package — the Python side of
      `@wiltech-labs/ngx-region-settings`.

## Known drift in other apps (reconcile against the template later)

- `insurly-api` `auth.py` dropped the `asyncio.Lock` around the JWKS fetch (reported to hang
  Cloudflare Workers); also accepts JWKS keys with no `use`.
- `fastapi-ai` `database.py` uses `CF_D1_ACCOUNT_ID` instead of `CF_ACCOUNT_ID`.
- `fastapi-ai` adds `core/common/errors.py`, `core/config/cors.py` (per-request CORS origins), `require_owner`.
- When `fastapi-ai` switches to core/auth/ai:
  - `DATABASE_MODE=d1_http` reads `CF_ACCOUNT_ID` (the template's name), not `CF_D1_ACCOUNT_ID`.
  - `CLERK_AUDIENCE` defaults to `wiltech-dev-api` when unset (template behaviour).
  - LLM failures raise `UpstreamError` (502) instead of `RuntimeError` (500);
    `tests/test_llm.py` expects `RuntimeError`.
  - `roles.to_role()` (case-insensitive Clerk roles) isn't in auth; keep it in the app or add it.
  - The chat search's `message_embeddings` store isn't ported; `resource_embeddings`
    (todos, posts) works as is through `DatabaseVectorStore`.
