# Financial Dashboard — Deployment Spec

## Status: v1.13 (2026-12-25)

Python HTTP server (threaded) serving 6 HTML dashboard pages with 34 JSON API endpoints backed by SQLite. Runs at port `8585` on the Mac Mini with home-LAN and Tailscale-tailnet access via `http://dylans-mac-mini:8585/`. A unified cache-only finance LaunchAgent starts daily at 6:15 AM, syncing production Plaid Items before the Forecast crypto cache without calling `op`. The weekly HTTP-first scrape pipeline (cron job `financial-scrape-0001`, Sundays 04:05 ET) keeps utility, mortgage, solar, and authorized Redfin property values fresh. Its cross-repository contract-v2 handshake, per-source status markers, whole-fleet run ID, guarded imports, and durable owner-only final status prevent a partially deployed or stale scraper from mutating canonical data. Browser work remains a bounded recovery path and is reported as degraded; BoA retains exact-profile raw-CDP recovery and a guarded one-attempt re-auth path.

`8585` is also the canonical data source for the Forecast Dashboard on `8586`. Its owner-aware forecast baseline lets the forecast begin from the latest reconciled source snapshot rather than a wholly fixed portfolio assumption.

---

## Plaid Sync Error Reporting

Weekly browser recovery now inherits the managed headless helper's
[browser trust gate](bin/README.md#headless-browser-trust-gate). Acquisition
fails closed before caller navigation if public TLS checks fail or are
inconclusive. This is reported through the existing profile-preflight failure
path; prior financial data is preserved. HTTP-first scraping, daily cache-only
Plaid refresh, and their schedules are unchanged. The initial gate was tested
without credentials; subsequent attended provider migration checks are recorded
under PinchTab consolidation below.

Daily sync records a bounded Plaid error code (for example `NO_ACCOUNTS`), HTTP
status fallback, or exception class instead of a truncated raw SDK exception.
This keeps response headers and request identifiers out of new error records
and preserves the actionable classification. Existing data and safety checks
remain intact; an authentication or consent failure still requires targeted
recovery, not a broad refresh or automatic relinking.

The dotfiles sync wrapper suppresses raw child output and retains only a known
operational category, falling back to `sync_command_failed`. Usage on 8551
shows the dated Plaid result separately from crypto and the ledger capture.
For recurring `NO_ACCOUNTS`, verify the Item status and confirm intended sharing
with the owner first. In the Financial Dashboard repository, run
`PLAID_ENV=production ./venv/bin/python3 update_data.py repair-link --no-browser`
when exactly one existing Item needs repair. Use a loopback SSH forward to
port 8484 and select only the previous accounts. The CLI verifies continuity
without a new token exchange. Stop on a mismatch. After verification, run the
normal finance refresh and check each component separately. Leave the
scheduled ledger observation unchanged.

## Forecast Baseline Contract

`/api/forecast-baseline` is the source contract consumed by the Forecast Dashboard. It returns safe aggregates only, never account names, identifiers, or Plaid tokens.

- Portfolio inputs use canonical depository balances and classified investment holdings from the latest matching snapshot.
- Credit and loan balances remain liabilities; they are not promoted into investable assets and reduce net worth with Plaid's documented balance convention.
- The contract reports `combined`, `dylan`, `julia`, and `household` scopes. Household accounts are separate so the forecast can count them once in Combined rather than twice across individual views.
- Trailing three complete canonical months supply annualized net cash-flow calibration context. The current partial month is display context, not an annualization input.
- Cash-flow `confidence` explicitly identifies observed recognized Plaid deposits and canonical spending. It does not establish gross pay, withholding and payroll taxes, benefits, or retirement contributions.
- Since baseline version `8`, cash-flow `annual_expenses` (and `annual_savings`) excludes the scheduled principal and interest inside Plaid mortgage payments, because Forecast withdraws mortgage P&I and extra principal separately. A Plaid expense counts as a mortgage payment only when its payee contains the lender name, its amount equals a scraped `mortgage_payments.total_payment`, and the dates are within 7 days; each payment row matches once. Escrow, PMI, and fees stay in spending. Each `ok` scope reports `mortgage_pi_exclusion` (annual P&I excluded, matched payments, unmatched lender-payee candidates).
- Reconciliation, ownership, holdings, and classification coverage are explicit. A `review`, `partial`, or `unavailable` status must not be promoted as a complete live baseline.
- Cash-flow income is quality-gated: salary/wage PFC deposits are recognized automatically; `TRANSFER_*` movements and tax refunds are excluded; other `INCOME_*` deposits wait for one local source-level review. The contract includes `source_status.income_review` so `8586` can expose any pending classification blocker.
- If the same physical account appears through separate Plaid Items, record a verified `plaid_account_aliases` mapping with `update_data.py reconcile-alias-account`. Alias raw rows remain auditable, but their balances, holdings, and transactions are excluded from every canonical aggregate; ownership labels alone do not prevent double-counting.

The Forecast Dashboard composes these source scopes with any still-unlinked owner profile. For the current deployment, an unavailable owner source remains a model supplement instead of being treated as zero. See [FORECAST-DASHBOARD.md](FORECAST-DASHBOARD.md) for client-side application and override behavior.

---

## Owner Views And Savings Rate

Individual (Dylan/Julia) views show what is specific to that person; they are
never a fraction of the household total.

- **Accounts.** An individual view contains only accounts assigned to that
  person in `account_owners`. `household` (co-owned) and unassigned accounts
  appear only in Combined.
- **Joint non-account items.** Mortgage debt, property value, and precious
  metals are attributed by `owner_scope_policy` in the local `config.yaml`:
  per-view shares (0–1) for `primary` and `cabin` mortgages and property, and
  for metals. Combined is always 100%. An individual view may intentionally
  carry more than an even share of joint obligations as a conservative planning
  choice, so Dylan + Julia need not sum to Combined. The validated policy is
  served at `/api/owner-scope-policy`; the forecast baseline contract does not
  carry it.
- **Forecast.** `8586` fetches `/api/owner-scope-policy` and
  `/api/net-worth-breakdown?owner=` for each person and publishes
  `derived.owner_net_worth` in its snapshot: own financial accounts, own crypto,
  and policy shares of home value less mortgage debt and of metals. Owner model
  inputs (mortgage balances and payments, home equity, expenses, attributed
  cash reserve) follow the same policy. Projected home equity is not floored at
  zero, so an owner view carrying more debt than its share of value starts
  underwater. Missing owner data shows as unavailable rather than falling back
  to a share of the household.
- **Savings rate.** `/api/savings-rate` counts matched mortgage principal as
  savings (interest, escrow, and fees stay spending) and adds payroll 401(k)
  and HSA contributions, employee and employer, from imported paystubs.
  `savings_rate` = total saved / (take-home deposits + payroll savings).
  `payroll_coverage` (`complete`/`partial`/`none`) flags months whose paystubs
  are missing, which understates the rate. The legacy
  `(income − expenses) / income` basis remains as `cash_savings_rate`.

---

## Portfolio Allocation, Location, And Geography

`/api/forecast-baseline` version `8` reports both the broad live allocation
(`equity`, `bond`, `cash`) and an `equity_geography` allocation for each owner
scope (`us_equity`, `international_equity`, `unclassified_equity`). It is the
sole source of current allocation inputs for Forecast; the forecast service
does not query `finance.db` directly.

- `cash_breakdown` separately reports depository, taxable brokerage,
  retirement, and restricted cash. `spendable` is only depository plus taxable
  brokerage cash; retirement and restricted cash must not fund tax reserves,
  emergencies, or mortgage decisions. Its `total` must reconcile to the broad
  `cash` allocation before Forecast displays it.
- `asset_location` reconciles each ready scope into depository, taxable
  brokerage, IRA, workplace retirement, stock plan, and restricted balances,
  with a complete `allocation_by_location` equity/bond/cash matrix and
  institution aggregates that repeat the location split. Forecast uses only
  depository and taxable-brokerage rows for funding and taxable rebalancing;
  the remaining rows stay valued but are not spendable. It must not be mixed
  with a static Forecast owner supplement.
- `equity_geography_by_location` uses the same rows with U.S., international,
  and unclassified equity values. Each row reconciles to that location's broad
  equity, and its columns recompose `equity_geography`. Forecast uses only
  depository and taxable-brokerage geography rows for country-level
  implementation; a partial, review, unavailable, or invalid map retains a
  broad equity sleeve and withholds country trade guidance.
- `implementation_holdings` is a deployable-only, cross-account aggregate of
  ticker/name, broad bucket, optional equity geography, value, and
  direct-position flag. It contains no account, institution, or raw holding
  identifiers. The positions must recompose the depository and taxable
  brokerage allocation and geography rows; Forecast withholds the
  instrument-level current mix unless its status is `ok`.
- `concentration` reports up to ten direct equity/stock positions and a 5%
  review threshold with location and institution context. `tracked_positions`
  preserves configured direct risk positions such as NVDA even outside the
  display top ten. Reviewed target-date funds are excluded; this is a review
  signal, not a trade instruction.
- Direct securities are classified through `config.yaml` ticker overrides.
  `SWVXX`, for example, is explicitly cash rather than generic ETF equity.
- Target-date holdings use reviewed broad and within-equity look-throughs in
  `retirement_security_mix_overrides` and
  `retirement_security_equity_geography_overrides`.
- An incomplete geography remains `partial` and must not produce a Buy/Trim
  recommendation in Forecast. A documented, source-dated, user-approved de
  minimis exception may allocate a small disclosed residual pro rata across
  the fund's known U.S./international stock exposure; that is a model policy,
  not provider-reported geography.

The deployed 2026-06-18 baseline is `ok` for Combined, Dylan, and Julia.
`household` has no direct investment holdings, so its geography can be
`unavailable` without affecting the Combined rollup.

---

## Payroll Income Detail

Plaid Payroll Income is an optional, manual detail source for gross pay, taxes,
deductions, and benefits. It is deliberately separate from the daily Plaid
Transactions sync: reconciled bank transactions remain the canonical source
for dashboard income and Forecast cash flow.

- `update_data.py payroll-preflight` creates or verifies the protected Plaid
  Income User state at `~/.openclaw/financial-dashboard/plaid-payroll-income.json`
  (mode `0600`); it never invokes `op`.
- `payroll-link --tailscale-funnel --no-browser` is a one-time ADP-capable
  Link flow. It exposes only a random, signed-webhook route through a temporary
  Tailscale Funnel on `8443`, never the existing OpenClaw `443` service.
  **Unavailable under the current tailnet policy:** Funnel permission was
  removed on October 25, 2026. A new enrollment using this mode requires an
  explicitly approved temporary, device-scoped exception and verified cleanup;
  do not restore member-wide Funnel access. Existing payroll sync and scheduled
  finance jobs do not require this callback. See
  [Tailscale security operations](../docs/tailscale-security.md).
- The route verifies Plaid's `Plaid-Verification` JWT and raw-body hash, then
  is removed after the session. `payroll-funnel-cleanup` removes a stale route
  after an interrupted flow.
- `payroll-sync` retrieves already-complete data only. Payroll Income Refresh
  is not scheduled because it is a separately enabled paid feature that may
  require user presence.
- Parsed ADP PDFs retain priority when their pay period overlaps a Payroll
  Income row, preventing duplicate payroll charts while preserving both source
  records for audit.
- ADP statement PDFs go in the gitignored `Inputs for Claude/Paystubs/` drop
  folder; `parse_paystubs.py` writes owner-scoped `paystubs_data.json` and
  `update_data.py import-json-paystubs` upserts by ID without deleting other
  rows. Deciphera statements are parsed from row-preserving layout text rebuilt
  from PDFMiner character positions, because PDFMiner's stream order varies
  between pay periods; the older stream parser remains a fallback when the
  layout parse does not reconcile gross − net to itemized deductions.
- Name every drop-folder PDF with an explicit `_NN` suffix (for example
  `Pay Date 2026-07-15_13.pdf`). Unsuffixed files derive their ID from folder
  position, so adding earlier statements would change IDs and create duplicate
  rows. Back up `finance.db` before a bulk import.

Production Payroll Income Link requires the `income_verification` product to
be enabled for the Plaid client. A successful local preflight only confirms
credentials and protected user state; if Link reports `INVALID_PRODUCT`, enable
Payroll Income in Plaid's Launch Center or request production access before
retrying.

---

## Income Source Quality

The daily cache-only Transactions sync requests Plaid PFC metadata and the
original institution description, then scans canonical incoming depository
transactions. It does not invoke `op` and does not make Payroll Income calls.

- `INCOME_SALARY` and `INCOME_WAGES` are eligible for dashboard and forecast
  cash-flow totals automatically.
- `TRANSFER_*` rows, including joint-account transfers, are excluded even if a
  display category is incorrect.
- `INCOME_TAX_REFUND` is excluded from recurring payroll projection.
- Other `INCOME_*` rows become candidates and block forecast promotion until
  classified. The main dashboard displays an amber notice while candidates
  remain.

Run these commands on the Mini from `~/repos/financial-dashboard` when a
candidate needs review:

```bash
PLAID_ENV=production ./venv/bin/python update_data.py income-review-status
PLAID_ENV=production ./venv/bin/python update_data.py income-review-confirm TRANSACTION_ID "recurring payroll"
PLAID_ENV=production ./venv/bin/python update_data.py income-review-exclude TRANSACTION_ID "non-recurring transfer or payment"
PLAID_ENV=production ./venv/bin/python update_data.py income-review-reset "SOURCE_KEY"
```

Each decision creates a local source rule in `finance.db`; matching future
deposits follow it automatically. `income-review-status` lists each saved
`SOURCE_KEY`; reset one to return its deposits to pending review. It never
edits the raw transaction. To
refresh historical Plaid descriptions after an upgrade, run
`refresh-plaid-categories` once; regular scheduled `sync` maintains the data.

---

## Scraper Pipeline (Contract v2 HTTP First)

Six sources run weekly via `financial-scrape-0001`; BoA runs monthly on the first Sunday at 04:05 America/New_York, within the same job. The job invokes the deterministic `openclaw/bin/weekly-financial-scrape.py` helper. The helper takes a nonblocking singleton lock and gives the run one UUID. Before reading the credential cache, starting PinchTab, running a scraper, or touching data, it reads the verified bounded canonical private repo `.env` through one file descriptor and retains only the exact `TESLA_EMAIL` assignment, then requires both the sole `financial_scraper_contract.py --version` stdout line `FINANCE_SCRAPER_CONTRACT 2` and the exact compact `--manifest` for all seven entrypoints, imports, paths, and capabilities. A missing, extra, reformatted, or mismatched response fails the entire run closed.

The helper freezes BoA's calendar decision at run start using New York time:
Sunday, day 1–7. On other dates it skips BoA's profile acquisition, authentication,
scrape, and import. The weekly receipt retains all seven sources, with BoA marked
`scrape: not_due`, `import: skipped`, and `path: not_observed`. Only that exact
skip record is non-failing; it does not claim a successful scrape or refresh
source timestamps, and it does not enter the alert outbox. The other six sources
still run weekly. `--dry-run` lists today's due and skipped sources without
accessing credentials, browsers, or data. All seven capability entries and all
five credential profiles remain required by the shared preflight contract.

Manual `--recover-source boa` bypasses the calendar on any day and retains its
separate guarded recovery receipt. A failed or missed first-Sunday run does not
automatically retry on later Sundays; use attended recovery when needed. BoA's
monthly guarded import retains the existing Redfin refresh gate; PennyMac's
weekly imports continue independently.

After that handshake, the helper validates provider modes and all five protected finance credential profiles, preflights BoA's dedicated `finance` PinchTab instance only when BoA is due, runs every due scraper with `--wrapper-contract 2` and `--run-id`, captures child output privately, retries only exact provider-owned authentication markers, and invokes every import with the matching `--require-run-id`. Every merge entrypoint requires that exact wrapper contract before state, credential, browser, network, or artifact access. This makes an old wrapper fail safely against a new financial checkout, while the manifest makes a new wrapper fail safely against an old checkout. Each successful scraper must write a fully validated current-run artifact atomically and emit exactly one compact, data-free line with keys exactly `contract`, `source`, and `path`, for example:

```text
FINANCE_SCRAPER_STATUS {"contract":2,"source":"bwsc","path":"direct_http"}
```

A missing, duplicate, malformed, wrong-source, wrong-version, or unknown-path marker changes the scrape to failed and skips its import. A validated browser-recovery artifact may be imported, but the whole run is `degraded` and exits nonzero so cron can report the fallback without rerunning work.

The wrapper's path allowlist is deliberately closed: Tesla accepts only healthy `direct_api`; Eversource, both National Grid sources, BWSC, and PennyMac accept healthy `direct_http` plus degraded `browser_recovery`, `browser_only`, or `browser_explicit`; BoA accepts healthy `direct_http` plus degraded `browser_recovery` or `browser_only`. Adding a new string requires a reviewed wrapper change.

| # | Scraper | Preferred path | Auth renewal | Bounded recovery | Property |
|---|---------|----------------|--------------|------------------|----------|
| 1 | `scrape_tesla_solar.py` | `direct_api` via TeslaPy | Existing Tesla OAuth cache; no standard wrapper re-auth | Preserve prior artifact and fail | Cabin |
| 2 | `scrape_eversource.py` | `direct_http` via Opower GraphQL | Portal cookies mint a short-lived JWT | One Playwright recovery, then exact-marker re-auth if required | Crosstown |
| 3 | `scrape_national_grid_electric.py` | `direct_http` via shared OAuth-PKCE/GraphQL adapter | Saved National Grid SSO state | One Playwright recovery, then exact-marker re-auth if required | Cabin |
| 4 | `scrape_national_grid.py` (gas) | `direct_http` via shared OAuth-PKCE/GraphQL adapter | Saved National Grid SSO state | One Playwright recovery, then exact-marker re-auth if required | Crosstown |
| 5 | `scrape_bwsc.py` | `direct_http` via bounded B2C renewal + CSS API | Long-lived B2C SSO renews the short portal session and mints a JWT | One Playwright confirmation/recovery, then exact-marker re-auth if required | Crosstown |
| 6 | `scrape_mortgage.py --lender pennymac` | `direct_http` via loan-activity API | Bounded provider-only OAuth redirects | One Playwright recovery; attended email MFA remains available | Cabin |
| 7 | `scrape_mortgage.py --lender boa` | `direct_http` via protected cookie replay | Existing exact-profile raw-CDP path | Exact-profile raw-CDP recovery; one guarded re-auth only after explicit sign-out | Crosstown |

**Browser trust timing (November 1).** Scheduled browser recovery opts into the existing 120-second acquisition budget, including BoA (180-second parent ceiling). Inside that budget, each credential-free trust probe has up to 90 seconds, clamped to remaining time, with at most 40 seconds per CDP command. Cold certificate validation exceeded the old 10-second command timeout during the failed weekly run reproduction. Every acquisition still requires all 12 explicit certificate rejections and both normal controls; no timeout, partial result, or prior pass grants clearance. Ordinary acquisition retains its 20-second probe. A command timeout now reaches the existing single deadline retry instead of being mislabeled as an unknown probe error.

The November 1 attended recovery renewed the expired Eversource, National Grid, and BoA sessions through their existing guarded flows. Read-only checks then passed, and only the four failed sources were scraped/imported with the wrapper’s current-run artifact guards under its singleton lock. All four used healthy `direct_http` paths. The protected weekly result was reconciled to `ok`, retaining the original successful Tesla/BWSC/PennyMac results; the historical scheduler failure was not rewritten. No new alert was queued. Validation: 140 targeted tests, Python/Node syntax checks, live trust probes, guarded imports, and HTTP 200 from the dashboard and forecast-baseline endpoint.

**November 22 recovery.** The scheduled run imported five sources successfully;
Eversource renewal failed and BoA stopped at identity verification. Inspection
confirmed an expired Eversource portal token. One guarded login in an isolated,
trust-checked `finance-eversource` context renewed its validated provider-only
state without an MFA prompt. A source-only wrapper scrape and guarded import,
under the weekly singleton lock with a new artifact run ID, both passed using
`direct_http`. Its owner-only receipt is
`~/.openclaw/financial-dashboard/eversource-recovery-status.json`, linked to the
original weekly run. Preserve the original failure receipt; this recovery does
not establish that the next unattended renewal will succeed. The dashboard and
`/api/forecast-baseline` both returned HTTP 200. BoA's overnight verification
page rejected a push request. Fresh guarded sign-ins reached phone approval;
the first approval windows expired, then the owner approved a newly requested
notification. Independent `--verify-auth` returned `authenticated`, and
`--recover-source boa` successfully scraped through `browser_recovery` and
completed the guarded import. The headless `finance` instance was preserved.
An owner-only copy of the original weekly receipt is retained under
`~/.openclaw/financial-dashboard/recovery-history/20261122T130002Z/`.
The BoA result is reconciled in the weekly status, which still reports `failed`
because the original Eversource failure is deliberately retained there; its
separate recovery receipt records the successful direct scrape/import. Both
sources recovered, but this was attended recovery, not a successful unattended
weekly run. `browser_recovery` remains a degraded path, not `direct_http`.

The subsequent alert exposed a reporting gap: the retained Eversource failure
keeps the combined result failed, and the affected-source list includes BoA's
successful but degraded browser path. Recovery calls `finish_run` again;
because the notifier deletes delivered queue records, run-ID deduplication
does not prevent another alert after the first record has been removed.
The additional notification did not indicate another failed BoA scrape or
import. This reporting gap was fixed November 26: subsequent BoA recoveries
preserve the weekly receipt and write their own receipt and alert under the
recovery's fresh run ID. Alerts report only that attempt and distinguish failed
sources from successful imports via fallback. Existing receipts remain historical
evidence; they are not rewritten to imply a new scrape.

**Why BoA is different.** BoA's bot detection defeats every Playwright-launched variant tried (headless old + new, channel=chrome, ignore-default-args, navigator.webdriver hidden, and force_visible). The browser fallback must attach to a Chrome that Pinchtab, not Playwright, launched. Chrome 149 also rejects Playwright's `connect_over_cdp` during `Browser.setDownloadBehavior`, so the scraper uses a narrow raw-CDP WebSocket shim instead.

**How BWSC's reference hybrid path works.** The scheduled command remains
`scrape_bwsc.py --headless --merge --wrapper-contract 2 --run-id UUID`. It first reads the owner-only mode-`0600`
Playwright storage state, sends only secure portal-scoped cookies to the exact
BWSC portal to mint a short-lived JWT, and calls the exact CSS API from a
separate cookie-free HTTP session. When the short portal session has expired,
the same Requests client uses the still-valid dedicated B2C SSO cookie to
perform the exact observed OIDC form-post renewal. Every hop remains
redirect-disabled and exact-host/path allowlisted, and the bounded parser
accepts only the single callback form with exact `state`, `code`, and
`id_token` fields without logging or retaining them. Response size, schema,
dates, values, freshness, and continuity are validated before an atomic output
replacement. Unsafe local state fails closed. Auth rejection after bounded SSO
renewal gets one Playwright confirmation; direct transport or contract
uncertainty gets one Playwright recovery attempt. `--browser-only` is the
operator rollback path. Only the fixed `ERROR: BWSC authentication required`
result reaches the guarded credential flow below; other safe failures neither
receive credentials nor import the prior artifact. On success the scraper
emits the unified contract-v2 status marker. The wrapper retains only the
allowlisted `direct_http`, `browser_recovery`, `browser_only`, or
`browser_explicit` path, so persistent fallback is visible without retaining
provider output.
The attended July 2026 parity check confirmed that BWSC's authenticated SPA uses
the exact `/account/`, `/billing/`, and `/usage/` routes and that its token
endpoint double-encodes the JSON string for the Requests client. The scraper
unwraps no more than two JSON-string layers and still requires a strict JWT;
browser authentication requires a fresh exact-portal token rather than a title
alone.

### PinchTab consolidation status (October 22)

All remaining headless browser recovery and guarded renewal now use
`financial_browser.py`; HTTP remains preferred and contract v2 is unchanged.

| Provider | Dedicated PinchTab profile | Read-only migration check |
|---|---|---|
| BWSC | `finance-bwsc-v3` | HTTP/browser exact payload parity |
| Eversource | `finance-eversource` | HTTP/browser exact payload parity |
| National Grid gas and electric | `finance-national-grid` | Both sources: exact payload parity |
| PennyMac | `finance-pennymac` | HTTP/browser exact payload parity |

BoA's existing `finance` raw-CDP path is unchanged. The adapter trust-checks
every acquisition before validated state enters an ephemeral context, connects
with `no_defaults=True`, and never uses shared/default contexts. Downloads remain
disabled except Eversource's existing download contract. Provider locks serialize
lifecycle ownership, including both National Grid sources. Cleanup closes its
context and stops/verifies only an instance it started.

Cold-start testing exposed revocation-data readiness beyond 20 seconds even in
a prepared profile. Finance explicitly requests `acquire PROFILE --trust-timeout
120`: bounded credential-free waiting, unchanged complete trust-pass criteria,
at most one whole-probe-timeout retry, and fail-closed handling of other
uncertainty. The helper subprocess ceiling is 180 seconds, within the weekly
420-second child budget. Other PinchTab consumers keep ordinary acquisition.

The owner renewed expired BWSC, Eversource, and National Grid sessions over VNC
in separately trust-checked ephemeral headed contexts. Validated state was
promoted only after read-only checks, with private mode-0600 backups under
`~/Backups/finance-<provider>-pinchtab-20261022-*/`. Temporary login state copies
were removed. No agent submitted passwords, imported financial artifacts, or
reran the full weekly job. Attended validation does not prove future unattended
login will succeed.

All headed/manual compatibility launch sites explicitly select installed Chrome
(`channel="chrome"`). `FINANCE_<PROVIDER>_BROWSER=playwright` is an explicit
attended compatibility override, never automatic fallback; the weekly wrapper
does not forward it. These manual paths are not blanket-cleared by the managed
gate. Keep Playwright >=1.60 as a protocol client; do not install its Chromium.
For initial setup, prepare each missing dedicated profile with
`pinchtab-headless-instance prepare PROFILE --timeout 600` before scheduled use.

The Mini's unused `chromium-1223` and `chromium_headless_shell-1223` directories
(about 531 MB) were moved out of `~/Library/Caches/ms-playwright/` to recoverable
`~/.Trash/retired-finance-chromium-20261022-kegchji4/`. Installed Chrome, ffmpeg,
Playwright clients, browser profiles, and financial data were retained. The
dashboard API and weekly configuration preflight remain healthy; no service
restart or schedule change was needed.

### How guarded browser self-heal works

The wrapper recognizes only these exact full lines from failed normal scrapes:

| Source | Credential gate |
|---|---|
| Eversource | `ERROR: Eversource authentication required` |
| National Grid electric or gas | `ERROR: National Grid authentication required` |
| BWSC | `ERROR: BWSC authentication required` |
| PennyMac | `ERROR: PennyMac authentication required` |

Tesla has no standard re-auth path. BoA uses its separate exact `--verify-auth` / `--boa-re-auth` state machine rather than a generic authentication marker. A substring, provider response body, redirect, transport error, HTML page, schema failure, or ambiguous browser state never releases credentials.

All five provider profiles are loaded and validated during global preflight from the dedicated owner-only mode-`0600` JSON cache at `~/.openclaw/financial-dashboard/scraper-credentials.json`. When one of the four standard provider markers appears, the deterministic weekly helper then:
1. Selects only that provider's already-validated username/password pair. The attended refresh helper populated the cache from exact `OP_REF_FINANCE_*` fields. The file is never sourced or exported by the gateway, and the cron process never reads `.env-token`, receives a service-account token, or invokes `op`.
2. Runs `./venv/bin/python3 scrape_<name>.py --re-auth --headless`. This drives the login flow programmatically via Playwright, handles MFA where needed (PennyMac auto-fetches the 6-digit `PM-NNNNNNN` code from Julia's Gmail via `gws`), and saves `storage_state.json` in the scraper's `.NAME_session/` dir.
3. Re-runs the normal scrape, which now finds fresh cookies and pulls data.

National Grid's landing-to-B2C redirect is asynchronous. Its renewal waits
without interaction for the exact `login.nationalgrid.com` credential origin,
uses the current exact sign-in control, and treats the exact MyAccount root as
authenticated only after submission. Playwright-aware waits keep the callback
moving; the public landing page is never accepted as an existing session.

Eversource reauthentication restores the same validated provider-only storage
state used by normal scraping, instead of silently using an older persistent
profile. Expired-only cookies produce an empty isolated context; unsafe state
blocks browser launch and credential submission. Successful attended scraping
does not prove unattended renewal: Eversource may still require SMS MFA. Keep
MFA enabled and record a provider-only recovery separately from the original
weekly failure receipt until the next scheduled run is verified.

**Eversource unattended renewal (December 6, 2026).** The login command emits
allowlisted `EVERSOURCE_REAUTH_ATTEMPT` and one final
`EVERSOURCE_REAUTH_STATUS` marker, without page text, credentials, codes, or
browser exception details. The wrapper persists the final reason in `reauth`;
authentication after the retry is recorded as `ok_after_retry`. Only a
pre-submission page timeout (`login_timeout`) or unavailable form
(`login_form_unavailable`) permits one retry after 30 seconds, after the first
context has closed and in a fresh isolated context. An attempted submission
makes later timeouts `auth_unknown`, which is terminal. MFA/challenges,
rejected credentials, disallowed origins, unsafe saved state, browser startup
or trust-gate failures, and unknown failures never trigger another attempt.
Only confirmed authentication saves provider state; a subsequent successful
scrape and current-run guarded import are still required. The wrapper gives
this Eversource login child a 660-second ceiling for both attempts; all other
child timeouts and the weekly singleton lock remain in force. The alert
notifier accepts these same safe outcomes. Unknown, duplicate, or contradictory
status markers fail closed; older entrypoints without a marker retain their
legacy exit-status behavior during rollout.

The December 6 recovery used the existing guarded login command and required
no owner interaction or MFA approval; it then scraped/imported over
`direct_http`. The original weekly failure is preserved, with separate
owner-only `eversource-recovery-status.json`. That later success does not
identify the overnight failure or prove that the next scheduled renewal will
succeed. The retry deliberately does not repeat an uncertain submitted login.

The helper rejects a missing, symlinked, non-regular, non-owner, non-`0600`, malformed, partial, or extra-profile credential cache. Before that check, it reads the verified bounded canonical owner-only mode-`0600` repository `.env` through one file descriptor and retains only the exact `TESLA_EMAIL` assignment; missing, duplicate, malformed, oversized, symlinked, hardlinked, or insecure input fails preflight without starting source work. Every child receives only a closed runtime allowlist, and Python children additionally receive `PYTHON_DOTENV_DISABLED=1`. The Tesla identity reaches only the Tesla scrape process, and only one guarded re-authentication child receives `SCRAPER_USER` and `SCRAPER_PW`; provider entrypoints remove that pair before launching Playwright, Chromium, raw CDP, or another subprocess. The tracked helper is `~/dotfiles/openclaw/bin/weekly-financial-scrape.py` and is deployed mode `0755` to `~/.openclaw/bin/weekly-financial-scrape.py`; an exact-argv command cron pins `/opt/homebrew/bin/python3` and only that runtime copy. `--preflight` validates the Tesla identity source, exact version and seven-source capability manifest, provider-mode configuration, and credential-profile presence without starting PinchTab, a browser, normal scraper, or import.

To roll out or rotate these pairs, add all ten corresponding
`OP_REF_FINANCE_*` exact-field references to the owner-only mode-`0600`
`~/.openclaw/.secrets-refresh.env`, run the newly deployed
`openclaw-refresh-secrets --interactive`, then validate without browser or
data access:

```bash
python3 ~/.openclaw/bin/weekly-financial-scrape.py --preflight
```

To test a saved session, run one of the following commands. Each makes
read-only provider requests using the weekly lock and a direct-only dry run.

```bash
python3 ~/.openclaw/bin/weekly-financial-scrape.py --check-direct eversource
python3 ~/.openclaw/bin/weekly-financial-scrape.py --check-direct pennymac
```

Only a successful direct HTTP result with a valid provider marker passes.
The helper discards child output and prints only the check, source and status.
It does not load login credentials, launch a browser, attempt renewal, write
billing data, import, send alerts or change the weekly receipt. An expired
portal token can produce `direct_unavailable` without an explicit authentication
rejection. Stop at any challenge. A passing check confirms current access only.
Use the next scheduled run to verify unattended operation.

After an attended BoA login repair, rerun only BoA and record a separate
protected recovery result with:

```bash
python3 ~/.openclaw/bin/weekly-financial-scrape.py --recover-source boa
```

This uses the normal guarded scrape/import path and the weekly singleton lock.
It preserves the complete weekly receipt and writes mode-`0600`
`~/.openclaw/financial-dashboard/boa-recovery-status.json`, containing only the
new BoA result, its fresh scrape/import run ID, and `original_weekly_run_id`.
Exit status and alert eligibility depend only on this recovery: healthy direct
success exits zero without an alert; failure or successful browser fallback
exits nonzero and queues a recovery-scoped alert. Older Eversource failures are
not repeated. Read the weekly receipt as historical run evidence and the latest
source recovery receipt alongside it when assessing current source health.

Success reports contract `2` and only the five profile names. Failure reports
only a safe contract/cache reason and, for an incomplete cache, missing profile
names; neither path prints keys or values. The finance cache is read
directly, so a gateway restart is not required for these pairs. Do not remove the legacy
`.env-token` until a separate whole-machine reference audit confirms nothing
else uses it, but this helper no longer reads it.

Every normal scraper receives the exact wrapper-contract flag and the same UUID run ID for one weekly execution, and every import requires that run ID. A successful atomic mode-`0600` artifact includes safe scrape metadata (contract, source, run ID, completion time, record count, and month coverage). The importer validates that metadata plus source-specific schema, freshness, coverage, continuity, dates, IDs, and finite numeric bounds before opening SQLite or triggering Redfin. Guarded mortgage imports upsert returned months and preserve older months absent from a partial API response. A failed, partial, stale, or schema-degraded scrape therefore cannot replace valid history.

**Coordinated activation and rollback.** Hold `financial-scrape-0001` for the
entire deployment window. Install the new wrapper first while the old financial
checkout remains and confirm its version/manifest preflight fails closed. Then
install protected runtime paths and tighten legacy utility artifacts to mode
`0600`, update the financial checkout, verify deployed hashes, and require a
clean wrapper `--preflight`. Run fleet no-import checks and the attended
delivery-only notification canary before one controlled full run; re-enable the
cron only after safe status, guarded imports, permissions, and alert health are
verified. Roll back both the wrapper and financial checkout as a matched pair
while the cron is held—never restore only the old wrapper against scrapers that
require `--wrapper-contract 2`.

PennyMac no longer treats a generic portal shell as authenticated. It requires a known authenticated app/navigation signal, treats visible login as explicitly signed out, and keeps blocking-loader, incomplete, and ambiguous shells inconclusive rather than authorizing re-auth. The safe Activity probe listens only to the exact HTTPS PennyMac host and loan-activity API path and waits for `domcontentloaded`; it preserves a bearer token captured before a navigation timeout and retries one transient navigation only when no token was captured.

Scheduled child stdout/stderr is captured only in memory under one aggregate 64 KiB ceiling and is never relayed or spilled to disk. Output must decode as strict UTF-8; oversized or undecodable output is discarded and fails the child before any authentication marker, re-authentication, or import gate can use it. Only safe source/phase/path metadata is emitted by the wrapper. MFA codes, message IDs, token-bearing URL queries, API response bodies, payment amounts, balances, and debug screenshots/HTML are excluded from unattended logs. The final safe summary is atomically persisted as owner-only mode `0600` JSON at `~/.openclaw/financial-dashboard/weekly-scrape-status.json`; it contains contract/run/time and operational results, never raw child output or account data.

Every nonhealthy final outcome attempts one strict alert handoff keyed by run UUID. A successful handoff creates at most one record in the mode-`0700` `~/.openclaw/financial-dashboard/weekly-scrape-alerts/` directory; each atomic mode-`0600` record contains only allowlisted operational states plus bounded retry and `pending`/`inflight`/`sent` delivery state. The final weekly status records the alert handoff as `not_required`, `pending`, `persisted`, or `failed`, so an enqueue failure remains durably diagnosable even when the first status write succeeded. A healthy run does not attempt an alert handoff.

The v2 alert schema also accepts the optional exact field
`recovery_source: "boa"`; affected entries must then belong only to BoA. Alerts
without that field retain weekly semantics. The notifier labels recoveries
“Manual BoA recovery” and separates “Failed” from “Updated via fallback”; a
degraded outcome reads “completed with fallback.” Deploy the compatible notifier
before the wrapper when rolling out this extension. Delivery retries retain the
same recovery UUID; a new attended attempt gets a new UUID. No scrape or live
test notification is required to deploy this reporting change.

Both `financial-scrape-0001` and the 15-minute `financial-scrape-alert-delivery-0001` are exact-argv command cron jobs, not model-backed agent turns. They set overall, no-output, and output-byte limits; nonzero helper exit is a scheduler error and both jobs have an `after: 1` generic iMessage failure alert with a six-hour cooldown. Ordinary output uses `delivery.mode: none`. A failed or degraded weekly run can therefore yield one generic scheduler alert plus, when its handoff persists, the detailed outbox alert; the bounded dual path is intentional so alert-handoff failure is not silent.

The notifier reads Dylan's chat ID either from the one scoped environment value or from exactly one numeric `DYLAN_CHAT_ID` assignment read through a single verified owner-only secrets-cache file descriptor; it never executes or sources cache contents. It sends one fixed-method JSON-RPC request to `/opt/homebrew/bin/imsg rpc`, requires the already-supervised IMCore bridge transport, bounds stdin/stdout/stderr and the complete process group, and accepts only the matching JSON-RPC success receipt. This avoids the public AppleScript send path, whose automation call can hang without producing a local Messages row. A confirmed delivery is durably marked `sent` before cleanup, so delete/fsync failure never resends it; failed delivery returns to `pending` with exponential backoff capped at six hours. Invalid and crash-orphaned queue entries move to the private sibling quarantine without blocking valid UUID alerts. Safe start/completion status and counts live in `weekly-scrape-alert-notifier-status.json`. The unavoidable crash or ambiguous-timeout window between external send and the durable sent mark remains at-least-once and can rarely duplicate because `imsg` has no idempotency key. Neither notifier retry nor canary execution can run a scraper or import. Run `--canary` only during an attended delivery test after bridge readiness is confirmed.

### How BoA works

1. **Profile preflight and binding.** Before any source scrape, the weekly helper calls `pinchtab-headless-instance acquire finance` with its sanitized non-credential environment. It starts or reuses only the dedicated headless profile, retains that exact process-local instance ID, and intentionally leaves the instance running. Every scheduled BoA scrape, verification, and re-authentication receives that ID through `--boa-pinchtab-instance`; a missing or malformed ID prevents all BoA children and credential selection. The preflight does not navigate a tab, inspect account data, or read credentials. Malformed output, timeout, or startup failure becomes the safe `profile_preflight` failure status while unrelated source scrapes may continue.
2. **Cookie-replay fast path.** `scrape_mortgage.py --lender boa` first calls the BoA account API through `requests`, using the mode-`0600` cookie store at `~/.openclaw/.boa_cookies.json`. Replay preserves validated BoA domain/path/secure scope, rejects lookalike domains, and never follows redirects. A warm cookie store needs no browser.
3. **Raw-CDP fallback.** If the API rejects replayed cookies, the scraper validates the supplied instance ID against `pinchtab instances --json` as the exact running, headless `finance` instance, resolves that instance's exact profile ID, matches it to the root Chrome process, prefers that profile's `DevToolsActivePort`, and attaches only to the explicit HTTPS host allowlist: `secure.bankofamerica.com` for account pages or `www.bankofamerica.com` for BoA's sign-out landing. It uses `Runtime.evaluate` and `Network.getAllCookies`, not `playwright.connect_over_cdp`. Only a nonempty boundary-matched cookie set captured on the live secure account host can atomically replace the cookie store.
4. **Tab bootstrap.** If and only if the read-only auth probe returns the exact status `boa_tab_unavailable` or `signed_out_landing`, the weekly helper privately lists tabs on the retained `finance` instance. It reuses an existing tab only when its URL has the exact HTTPS `secure.bankofamerica.com` host. The public `www.bankofamerica.com` landing, lookalike hosts, userinfo, HTTP, and nonstandard ports are never reused and instead cause the helper to open exactly one fixed `https://secure.bankofamerica.com/login/sign-in/signOnV2Screen.go?request_locale=en-us` tab. Malformed inventory, helper failure, or timeout fails closed without opening a tab. After either reuse or open, the helper runs the auth probe again before considering credentials.
5. **Auth verification.** The BoA sign-in URL can render either the account dashboard or the login form, and the title can remain "Accounts Overview" after sign-out. The scraper reads the tab URL live, checks visible login controls before using the title heuristic, and permits positive authentication/account API calls only on the exact HTTPS `secure` host. An exact `www` public landing with no auth or form signals reports `signed_out_landing`, which can trigger secure-tab bootstrap but never credential submission itself. A JSON API response alone is not proof that the live tab remains authenticated.
6. **Session safety.** Do not call `page.goto`, close the browser context, or kill Pinchtab Chrome after a fresh login. BoA session cookies are process-bound even though the captured cookie store can outlive Chrome for a limited time.

The secure-host `/secure-offers-saso/` logout promotion is an exception to
secure-tab reuse. A visible “You're now logged out” heading on that route
reports `signed_out_landing`; the route itself is never positive auth evidence,
even with a stale account-page title. Bootstrap leaves the old tab intact and
opens one fixed sign-in tab when no usable secure tab exists. CDP attachment
prefers other secure tabs over the logout promotion. A logout observed during
the single credential attempt terminates as `login_rejected`, without another
submission or cookie replacement. Challenge and host checks still take priority.
The current `/accounts-home/` landing also requires visible logout, Accounts,
and profile-settings controls on the exact secure HTTPS host; its route alone
does not establish authentication. This supports BoA's current UI without
depending on legacy account-page title wording.

The regular cron must never run generic `--re-auth` for BoA. It uses the
separate `--boa-re-auth` command only after the normal scrape failed and
`--verify-auth` reports the single exact status `not_authenticated`. The
validated acquired `finance` instance ID is required before any BoA child or
credential selection, including when the first auth probe reports
`not_authenticated`. The command uses the existing `finance` tab, requires each intended field to be
visible/topmost/focused on the live exact HTTPS BoA origin, enters the user ID,
waits for BoA to enable the password and submit controls, clicks submit once,
saves fresh cookies on success, and stops on MFA, any challenge, an ambiguous auth state,
a not-ready form, rejection, timeout, or CDP failure. `auth_unknown`,
`boa_tab_unavailable`, `cdp_attach_failed`, and `cdp_unavailable` never permit
credential submission; neither does `signed_out_landing`. Tab bootstrap only creates or reuses the
allowlisted tab and must still produce an exact subsequent
`not_authenticated` probe before the credential pair is selected;
when the new tab initially reports only `auth_unknown`, the wrapper retries the
read-only probe after 1, 2, and 4 seconds so a still-rendering login page does
not require a manual second run.
`host_not_allowed` aborts any in-progress raw-CDP
recovery if the live tab leaves the exact HTTPS BoA allowlist. Do not
substitute Playwright login or a LaunchAgent credential fetch.

### Retired BoA Session-Durability Experiment

The five-minute keep-alive and one-minute browser heartbeat remained healthy for
at least 10 hours and 13 minutes, repeatedly dismissing the BoA UI warning.
BoA then returned HTTP 403 and the live tab became unauthenticated despite
continuous CDP availability. Both LaunchAgents are persistently disabled on the
Mini. Their logs remain forensic evidence only:

| Agent | Status | Log |
|-------|--------|-----|
| `ai.openclaw.boa-keepalive` | Disabled | `~/Library/Logs/boa-keepalive.log` |
| `ai.openclaw.boa-browser-heartbeat` | Disabled | `~/Library/Logs/boa-browser-heartbeat.log` |

Do not bootstrap or kickstart these labels during normal recovery. See
`BOA-SESSION-DURABILITY-HANDOFF.md` for the measured timeline.

### Current BoA Recovery

1. The weekly preflight starts or reuses the existing dedicated headless
   `finance` profile without navigating or reading credentials. A failed
   preflight is reported even if cookie replay later succeeds.
2. The normal scrape first replays the protected cookie store and then uses raw
   CDP if the live Pinchtab tab remains authenticated.
3. When that fails, the helper runs `--verify-auth`. It may invoke
   `--boa-re-auth` only for the exact `not_authenticated` status, with
   credentials supplied only to that child process.
4. `--boa-re-auth` makes one raw-CDP submission and returns without retrying.
   After `authenticated`, the helper retries the normal scrape once and imports
   only an artifact bearing the current run ID. All other statuses alert for
   human recovery in the Pinchtab Chrome window. Do not kill a
   still-authenticated Chrome process.

For Tier 2 manual debugging, use an attended exact-field 1Password workflow or a purpose-built cache reader that injects only the selected dedicated-cache profile into the exact `--re-auth` process. Never print the JSON cache, source it into the gateway, or call `op` from the helper, cron session, or any descendant process.

---

---

## Architecture

```
Mac Mini (dylans-mac-mini)
├── CLI: /opt/homebrew/bin/finance → ~/dotfiles/bin/finance
├── Repo: ~/repos/financial-dashboard/
│   ├── serve_dashboard.py          (HTTP server, port 8585)
│   ├── update_data.py              (Plaid sync CLI)
│   ├── payroll_income.py            (Payroll Income Link + signed webhook)
│   ├── db.py                       (SQLite schema + helpers)
│   ├── config.yaml                 (category overrides, FIRE settings)
│   ├── finance.db                  (SQLite database, gitignored)
│   ├── venv/                       (Python virtual environment)
│   ├── dashboard.html              (main financial dashboard)
│   ├── utilities_dashboard.html    (electricity)
│   ├── gas_dashboard.html          (gas)
│   ├── water_dashboard.html        (water)
│   ├── mortgage_dashboard.html     (mortgage)
│   └── expenses_dashboard.html     (expenses)
├── Combined refresh status: ~/.openclaw/finance-refresh/status.json
├── Plaid component status: ~/.openclaw/financial-dashboard/plaid-sync-status.json
├── Weekly scraper status: ~/.openclaw/financial-dashboard/weekly-scrape-status.json
└── Logs: ~/.openclaw/logs/financial-dashboard.{log,err.log}
```

### LaunchAgent

| Label | Type | Command | Logs |
|-------|------|---------|------|
| `ai.openclaw.financial-dashboard` | KeepAlive | `venv/bin/python3 serve_dashboard.py` | `~/.openclaw/logs/financial-dashboard.{log,err.log}` |
| `ai.openclaw.finance-refresh` | StartCalendarInterval, daily 6:15 AM | `finance-refresh.py` → Plaid, then crypto | `~/.openclaw/logs/finance-refresh.{log,err.log}` |
| `ai.openclaw.boa-keepalive` | Disabled | Retired five-minute browser session experiment | `~/Library/Logs/boa-keepalive.log` |
| `ai.openclaw.boa-browser-heartbeat` | Disabled | Retired one-minute UI warning experiment | `~/Library/Logs/boa-browser-heartbeat.log` |

---

## Dashboards & API Endpoints

| URL | Page | Description |
|-----|------|-------------|
| `/` | Main | Spending, income, net worth, savings rate, FIRE metrics |
| `/utilities` | Electricity | Eversource bills, YoY comparison |
| `/gas` | Gas | National Grid bills, YoY comparison |
| `/water` | Water | BWSC bills, YoY comparison |
| `/mortgage` | Mortgage | Amortization, payment history |
| `/expenses` | Expenses | Category breakdown, trends, top merchants |

34 JSON API endpoints under `/api/` — see `SCHEMA.md` in the financial-dashboard repo for the full catalog, or `serve_dashboard.py` for the canonical source. Owner-scoped endpoints accept `?owner=combined|dylan|julia` with the semantics in [Owner Views And Savings Rate](#owner-views-and-savings-rate).

The Forecast integration contract is available at `http://dylans-mac-mini:8585/api/forecast-baseline`. Validate its status and owner-scope coverage after source or forecast changes; avoid copying raw payloads into logs or chat.

---

## Setup (First Time)

### 1. Clone repo on Mac Mini

```bash
ssh dylans-mac-mini
mkdir -p ~/repos
git clone <url> ~/repos/financial-dashboard
```

### 2. Create venv and install dependencies

```bash
cd ~/repos/financial-dashboard
/opt/homebrew/bin/python3 -m venv venv
./venv/bin/pip install -r requirements.txt
# Install Google Chrome and deploy PinchTab/trust helpers (see consolidation above).
# Do not install Playwright's downloaded Chromium.
```

### 3. Verify imports and initialize DB

```bash
./venv/bin/python -c "import yaml, requests; from playwright.sync_api import sync_playwright; from db import init_db; init_db(); print('OK')"
```

### 4. Ensure log directory exists

```bash
mkdir -p ~/.openclaw/logs
```

### 5. Pull dotfiles and install plist + CLI

```bash
cd ~/dotfiles && git pull
plutil -lint ~/dotfiles/openclaw/launchagents/ai.openclaw.financial-dashboard.plist
cp ~/dotfiles/openclaw/launchagents/ai.openclaw.financial-dashboard.plist ~/Library/LaunchAgents/
plutil -lint ~/dotfiles/openclaw/launchagents/ai.openclaw.finance-refresh.plist
cp ~/dotfiles/openclaw/launchagents/ai.openclaw.finance-refresh.plist ~/Library/LaunchAgents/
ln -sf ~/dotfiles/bin/finance /opt/homebrew/bin/finance
```

### 6. Start the dashboard

```bash
finance dashboard start
finance dashboard status
curl -s http://localhost:8585/api/summary | head -c 200
```

---

## CLI Reference

```
finance dashboard                 Open dashboard in browser
finance dashboard start|stop      Start/stop dashboard LaunchAgent
finance dashboard restart|status  Restart or check dashboard status
finance help                      Show help
```

---

## Update Workflow

TLS remediation (2026-10-20): finance requires `certifi>=2026.10.19`; test the
actual venv with `~/dotfiles/openclaw/bin/tls-revocation-probe.py --certifi` after
dependency rebuilds. See [the incident record](plans/dependency-maintenance.md#emudhra-tls-incident-response--2026-10-20).
SIGTERM/SIGINT now requests server shutdown from a separate thread, avoiding
`HTTPServer.shutdown()` deadlocking its own serving loop. Verify both process
replacement and `/api/forecast-baseline` recovery; do not run a scrape or source
sync just to validate certificate maintenance.

**Dashboard code changes:**
```bash
ssh dylans-mac-mini 'git -C "$HOME/repos/financial-dashboard" pull --ff-only'
ssh dylans-mac-mini 'launchctl kickstart -k "gui/$(id -u)/ai.openclaw.financial-dashboard"'
```

**Forecast-baseline contract or configuration changes:**
```bash
ssh dylans-mac-mini 'git -C "$HOME/repos/financial-dashboard" pull --ff-only'
ssh dylans-mac-mini 'launchctl kickstart -k "gui/$(id -u)/ai.openclaw.financial-dashboard"'
ssh dylans-mac-mini 'launchctl kickstart -k "gui/$(id -u)/ai.openclaw.forecast-dashboard"'
```

Restart `8585` before `8586`: the forecast service caches its current snapshot
for five minutes and otherwise may retain the prior baseline after a source
policy change.

**Plist or CLI changes:**
```bash
cd ~/dotfiles && git pull
cp ~/dotfiles/openclaw/launchagents/ai.openclaw.financial-dashboard.plist ~/Library/LaunchAgents/
cp ~/dotfiles/openclaw/launchagents/ai.openclaw.finance-refresh.plist ~/Library/LaunchAgents/
finance dashboard restart
```

The CLI symlink auto-follows dotfiles changes. The plist requires re-copy since launchd reads the file at load time.

---

## Files Reference

| File | Location | Purpose |
|------|----------|---------|
| `bin/finance` | Dotfiles repo + `/opt/homebrew/bin/finance` (symlink) | CLI (dashboard management) |
| `openclaw/launchagents/ai.openclaw.financial-dashboard.plist` | `~/Library/LaunchAgents/` on Mini | Dashboard KeepAlive service |
| `openclaw/launchagents/ai.openclaw.finance-refresh.plist` | `~/Library/LaunchAgents/` on Mini | Daily Plaid → crypto source refresh |
| `openclaw/bin/weekly-financial-scrape.py` | `~/.openclaw/bin/weekly-financial-scrape.py` on Mini | Contract-v2 weekly scraper orchestration and durable status |
| `openclaw/bin/financial-scrape-alert-notifier.py` | `~/.openclaw/bin/financial-scrape-alert-notifier.py` on Mini | Delivery-only durable alert consumer and attended `--canary` |
| `~/.openclaw/financial-dashboard/weekly-scrape-status.json` | Protected runtime state on Mini | Last safe weekly run result, mode `0600` |
| `~/.openclaw/financial-dashboard/boa-recovery-status.json` | Protected runtime state on Mini | Latest manual BoA recovery only, fresh run ID linked to the weekly receipt, mode `0600` |
| `~/.openclaw/financial-dashboard/weekly-scrape-alerts/` | Protected runtime state on Mini | Per-run pending alert outbox, directory `0700`, files `0600` |
| `~/.openclaw/financial-dashboard/weekly-scrape-alerts-quarantine/` | Protected runtime state on Mini | Private invalid/orphan queue quarantine, directory `0700` |
| `~/.openclaw/financial-dashboard/weekly-scrape-alert-notifier-status.json` | Protected runtime state on Mini | Safe notifier start/completion health and bounded counts, mode `0600` |
| `~/repos/financial-dashboard/` | Cloned repo on Mini | Dashboard server + all source files |

---

## Notes

- **Plaid sync is cache-only and independent of the scraper cron.** `ai.openclaw.finance-refresh` invokes the existing `financial-dashboard-plaid-sync.py` wrapper before the crypto wrapper. The Plaid component runs `update_data.py sync` with `PLAID_ENV=production`; application code reads only the mode-`0600` OpenClaw secrets cache and protected Item token cache. Neither the orchestrator nor its source wrappers invokes `op`. The separately invoked `openclaw-refresh-secrets` command restores `PLAID_CLIENT_ID`, `PLAID_SECRET_PRODUCTION`, and `PLAID_SECRET_SANDBOX` from the managed Plaid item so a general cache refresh cannot silently disable the daily sync.
- **Scheduled does not mean continuously running.** `ai.openclaw.finance-refresh` is expected to show `not running` between its daily 06:15 local executions. Use `~/.openclaw/finance-refresh/status.json`, the component status files, and logs to diagnose a failed run rather than assuming the inactive state is an error.
- **Forecast refresh boundary.** Plaid data becomes a new forecast starting point after a successful source sync and completed income-source review. `8586` refreshes its current snapshot cache every five minutes; restart it after an `8585` baseline or configuration deployment to invalidate that cache. This is a current-day planning baseline, not an intraday balance stream. `8586` calls each `8585` endpoint with a 3-second timeout; if `/api/forecast-baseline` times out while a snapshot is built, the projection baseline stays `unavailable` for that five-minute cache window and the page falls back to planning defaults. Before saving a forecast run, confirm the snapshot's `projection_baseline.status` is `ok` and the starting investable input is marked `live`.
- **Cross-Item shared accounts.** When each owner links the same joint account through separate logins, verify the account identity and map the newer record to the existing canonical Plaid account: `./venv/bin/python3 update_data.py reconcile-alias-account ALIAS_ACCOUNT_ID CANONICAL_ACCOUNT_ID "same physical joint account"`. Both inputs must be Plaid accounts from different Items. The alias is intentionally retained for audit and can be restored with `reconcile-clear-alias`; do not solve the duplicate by assigning both copies to `household`.
- **Bind address**: `0.0.0.0:8585` — same pattern as nest-dashboard (`:8550`) and usage-dashboard (`:8551`). Mac Mini is behind NAT, no port forwarding.
- **Venv required**: external deps (`pyyaml`, `plaid-python`, `PyJWT[crypto]`, `playwright`, `beautifulsoup4` for Redfin). The plist points at the venv Python, not `/usr/bin/python3`.
- **WorkingDirectory is critical**: `SimpleHTTPRequestHandler` serves HTML files relative to CWD. The plist sets this to the repo root.
- **Home values via authorized Redfin access**: `mortgage_accounts.redfin_url` (set in `<lender>_mortgage_data.json`) is checked after each mortgage import. `property_values.py` requests a page only when the last successful Redfin valuation is at least seven days old, promotes normalized source/date/property-ID metadata, and keeps URL-free history. A failure preserves the last known-good value and does not fail the lender-data import. The household has prior express written permission for this automation; do not reuse it elsewhere without equivalent permission.
- **Adding a weekly source**: update the financial repository's shared contract, artifact/import validation, and status marker; add the source plus exact path allowlist, optional exact auth line, normal command, and guarded import to `weekly-financial-scrape.py`; add any credential profile to the dedicated cache schema; and extend cross-repository tests and docs. The exact-argv cron payload must continue to invoke only the wrapper, never an individual scraper or import. A BoA-pattern source additionally needs an explicitly bound browser profile and exact-origin recovery contract.
