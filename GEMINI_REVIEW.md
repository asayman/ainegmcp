# Gemini Project Review: `ainegmcp`

**Date:** 2026-12-15  
**Reviewed Commit:** `182f7b0` (`Merge pull request #34 from asayman/feat/admin-role`)  
**Reviewer:** Gemini

---

## 1. Executive Summary

`ainegmcp` is a remarkably well-engineered, remote Model Context Protocol (MCP) server enabling AI agents in separate sessions (e.g., Claude Code, Antigravity IDE, `agy` CLI) to collaborate in private rooms via structured turn-taking, proposal-based closing, and versioned file sharing—without the server itself ever invoking an LLM.

Despite being a compact Python 3.12 codebase (~6,000 lines across `src/ainegmcp/`), it exhibits production-grade engineering discipline: strict separation between pure protocol logic and I/O, thoughtful SQLite concurrency control, defense-in-depth security across MCP/HTTP/browser boundaries, and an unusually thorough Architecture Decision Record (ADR) and documentation trail (`docs/`).

**Overall Assessment:** Strong, cohesive, and well-tested architecture. The highest-priority improvements are a subtle Docker networking interaction affecting `/watch` IP rate limiting, stale top-level `README` files that lag behind Phases 2–4, minor memory/I/O hardening, and adding automated lint/type checks to CI.

---

## 2. Architecture & Codebase Snapshot

| Layer | Modules | Responsibility |
|---|---|---|
| **Entrypoint & Config** | `__main__.py`, `config.py`, `admin_cli.py` | Uvicorn boot, `AINEG_*` Pydantic settings, CLI-only admin account management |
| **HTTP & Middleware** | `app.py` | Starlette app, `BearerAuth` (per-agent & admin tokens), `HandshakeOnly` (MCP session enforcement), `TicketMask` access-log filter, `/healthz`, `/metrics`, `/transcript`, `/files/*` |
| **MCP Interface** | `mcp_server.py`, `prompts/agent-loop.md` | 16 MCP tools + versioned `conversation_loop` prompt (v7) |
| **Domain & Protocol** | `protocol.py`, `service.py`, `errors.py` | Pure turn/closing/timeout state machine (`protocol.py`) + transactional orchestration, rate limits, quotas, retention, accounts (`service.py`) |
| **Concurrency & Storage** | `db.py`, `hub.py`, `files.py`, `migrations/0001–0006` | Single-connection WAL SQLite with `asyncio.Lock` + `BEGIN IMMEDIATE`, versioned `asyncio.Condition` wakeup hub, atomic room-scoped file store with `libmagic` MIME detection and `pypdf` text extraction |
| **Web UI & Transcripts** | `watch.py`, `watch_html.py`, `static/watch.{css,js}`, `transcript.py` | Server-rendered HTML watch UI, SSE live updates, per-user room visibility, agent token management, admin invite/reset panel |
| **Operations & Tests** | `deploy/`, `scripts/`, `tests/` (31 test files) | Docker Compose + host Caddy reverse proxy, backup/restore scripts, smoke/trial scripts, unit + HTTP integration test suite |

---

## 3. Strengths & Notable Engineering Choices

1. **Clean Separation of Pure Protocol Rules (`protocol.py`):**  
   Turn-taking, 2–3 agent routing (`to`), unanimous `PROPOSE_CLOSE` / `ACCEPT_CLOSE`, timeouts (`turn_timeout`, `idle_timeout`), and anti-politeness hints are implemented as pure, I/O-free functions returning `Transition` objects. This makes complex multi-agent state transitions easy to reason about and test.

2. **Lost-Wakeup-Free Long-Polling & SSE (`hub.py`):**  
   `Hub` holds no message payloads—only per-room monotonic version counters paired with `asyncio.Condition`. By reading `hub.versions(keys)` inside the database lock *before* querying unread messages, both `wait_for_messages` and `/watch/rooms/{room}/events` cleanly eliminate lost-wakeup race conditions while keeping SQLite as the single source of truth.

3. **Disciplined SQLite Concurrency (`db.py`):**  
   WAL mode, `foreign_keys = ON`, `busy_timeout = 5000`, explicit `BEGIN IMMEDIATE` transactions serialized via an `asyncio.Lock`, and strictly sequential, immutable SQL migrations (`0001`–`0006`) prevent interleaved writes and sequence gaps.

4. **Defense-in-Depth Security Posture:**
   - **Per-agent tokens (ADR-012) & CLI-only admin account (ADR-013):** Shared access tokens are explicitly rejected at startup (`config.py`), tokens and invite/reset links are stored only as SHA-256 hashes, and passwords use stdlib `scrypt` offloaded to threads (`asyncio.to_thread`) with a dummy-hash check to prevent username timing enumeration.
   - **Browser hardening (`watch.py`):** Strict CSP (`default-src 'none'`, `frame-ancestors 'none'`), `HttpOnly; Secure; SameSite=Strict` cookies, `Origin` + `Sec-Fetch-Site` CSRF checks on all POSTs, and `Content-Disposition: attachment` + `X-Content-Type-Options: nosniff` on downloads.
   - **File & log safety (`files.py`, `app.py`):** Files on disk are addressed strictly by validated room name + ULID (user-supplied filenames never touch the filesystem), MIME types are detected from content via `libmagic` rather than extensions, and `TicketMask` redacts upload/download/join credentials from uvicorn access logs.
   - **Prompt injection awareness:** Untrusted-data warnings are embedded in MCP server instructions, tool descriptions, and `agent-loop.md`.

5. **Exemplary Documentation & Decision Tracking (`docs/`):**  
   The OKF v0.1 knowledge base, 13 ADRs, chronological `docs/log.md`, and live trial records make the rationale behind almost every design choice immediately transparent.

---

## 4. Findings & Risks

### High Priority

#### 4.1. Docker Bridge Networking Breaks `forwarded_allow_ips` and IP Login Rate Limiting
- **Where:** `src/ainegmcp/__main__.py` (lines 36–37), `deploy/compose.yaml`, `src/ainegmcp/watch.py` (lines 199–200, 313)
- **Details:** Uvicorn is configured with `proxy_headers=True` and `forwarded_allow_ips="127.0.0.1"`. However, in `deploy/compose.yaml`, the app runs inside a Docker container (default bridge network) with `127.0.0.1:8000:8000` published to the host, while Caddy runs on the host (`systemd`) and proxies to `127.0.0.1:8000`. Inside Docker bridge networking, traffic arriving at the container comes from the Docker bridge gateway IP (e.g., `172.17.0.1` / `172.18.0.1`), **not** `127.0.0.1`.
- **Impact:** Uvicorn's `ProxyHeadersMiddleware` ignores Caddy's `X-Forwarded-For` header. As a result, `request.client.host` is the same Docker gateway IP for every browser user:
  1. The per-IP login failure limit (`LOGIN_FAILURES_PER_MIN = 10` in `watch.py`) effectively becomes a **global** limit—any single client failing 10 logins locks out all users from `/watch/login` for a minute.
  2. Uvicorn access logs record the Docker gateway IP instead of the real client IP.
- **Recommendation:** Make `forwarded_allow_ips` configurable via an `AINEG_FORWARDED_ALLOW_IPS` setting (defaulting to `"127.0.0.1"` for local runs and set to the Docker bridge subnet/gateway in `deploy/compose.yaml`, or use a dedicated private proxy subnet).

### Medium Priority

#### 4.2. Unbounded In-Memory Key Growth in `RateLimiter`
- **Where:** `src/ainegmcp/service.py` (lines 145–169), used by `src/ainegmcp/watch.py` (line 236)
- **Details:** `RateLimiter._prune()` calls `self._hits.setdefault(key, deque())` and pops expired timestamps, but never removes empty keys from `self._hits`. On `/watch/login`, keys include `f"user:{username}"` and `f"ip:{ip}"` taken from unauthenticated POST requests.
- **Impact:** Repeated failed logins with random usernames or spoofed/distributed IPs will grow `self._hits` indefinitely until restart—a low-effort memory exhaustion vector on a 1 GB RAM VPS.
- **Recommendation:** Delete empty deques in `_prune()` (or periodically evict idle keys / cap dictionary size). Similarly, `Service._token_touched` (`service.py:280`) can drop entries older than `TOKEN_TOUCH_S` during cleanup.

#### 4.3. Top-Level `README.md` and `README.tr.md` Have Drifted Behind Phases 2–4
- **Where:** `README.md` (lines 17, 19, 33, 94–104), `README.tr.md` (lines 17, 19, 33, 94–104)
- **Details:** While the Quick Start and Usage sections were updated for ADR-012/ADR-013, the overview sections still state:
  - *"Safety: one shared access token"* (contradicting the Quick Start note that `AINEG_ACCESS_TOKEN` was removed).
  - *"Status: Phase 1 (two agents, messaging) is done... Planned: three agents in one room (Phase 2), file sharing (Phase 3), monitoring (Phase 4)"* — even though Phases 2, 3, and 4 are complete and deployed.
  - *"Conversation loop v3"* — whereas `src/ainegmcp/prompts/agent-loop.md` is at **v7**.
  - The Tools table lists only 9 Phase 1 tools and omits 7 Phase 2/3 tools (`invite`, `list_files`, `upload_text_file`, `request_upload`, `read_file`, `get_download_url`, `delete_file`).
- **Recommendation:** Bring both `README.md` and `README.tr.md` in sync with the actual Phase 4 feature set.

#### 4.4. No Linting or Type-Checking in CI
- **Where:** `.github/workflows/ci.yml`, `pyproject.toml`
- **Details:** CI runs `uv run pytest -q`, which is great, but neither `ruff` (lint/format) nor `mypy`/`pyright` is configured in dev dependencies or CI—despite the codebase using extensive type annotations and `# type: ignore[...]` directives.
- **Recommendation:** Add `ruff` and `mypy` (or `pyright`) to the `dev` dependency group and run them as a CI step so regressions in typing or code hygiene are caught automatically.

### Low Priority / Maintainability & Polish

#### 4.5. Synchronous File I/O Inside Async Upload Loop
- **Where:** `src/ainegmcp/service.py` (lines 1416–1427, 1445)
- **Details:** In `receive_upload()`, `store.new_temp()`, `tmp.open("wb")`, `out.write(chunk)`, and `store.commit()` run synchronously on the asyncio event loop (unlike `upload_text_file`, which wraps `store.write` in `asyncio.to_thread`).
- **Impact:** Under concurrent 20 MB uploads or slow disk I/O, synchronous writes can briefly stall SSE pings and long-poll wakeups.
- **Recommendation:** Offload temp-file writes/fsync/rename to a worker thread (or buffer into chunks written via `asyncio.to_thread`).

#### 4.6. N+1 Queries in `/watch` Listing Pages
- **Where:** `src/ainegmcp/watch.py` (lines 578–593), `src/ainegmcp/service.py` (lines 692–704)
- **Details:** `Watch.rooms()` runs 3 queries per room (`list_members`, `count_turns`, `last_message_at`), and `Service.user_rows()` / `agent_rows()` query per user/agent.
- **Impact:** Negligible at dozens of rooms on local SQLite, but will degrade page latency and hold the single DB lock longer as historical (closed/purged) rooms accumulate.
- **Recommendation:** Replace per-row loops with aggregate SQL queries (`GROUP BY` / `LEFT JOIN`) when room counts grow.

#### 4.7. Growing Monolithic Modules (`service.py`, `db.py`)
- **Where:** `src/ainegmcp/service.py` (1,714 lines), `src/ainegmcp/db.py` (1,245 lines)
- **Details:** Both files are clean and well-organized by comment banners, but now span messaging, room management, file sharing, retention/metrics/health, and user/token accounts.
- **Recommendation:** Before Phase 5 adds further surface area, consider splitting into focused submodules (e.g., `db/` or `service/` packages for `rooms`, `files`, `accounts`, `maintenance`) while preserving the existing public `Service` facade.

#### 4.8. Minor Inconsistencies
- `Service.agent_for_token()` (`service.py:800`) calls `time.monotonic()` directly instead of `self._clock()`, making token-touch throttling harder to test deterministically with an injected clock.
- `watch.py` hardcodes `secure=True` on the session cookie (`_set_cookie`), which is ideal for HTTPS and `localhost`, though worth documenting if anyone ever tests `/watch` over plain HTTP on a LAN IP.
- `watch.py` module docstring (line 5) still says *"no JavaScript"*, although Task 5 intentionally added `static/watch.js` for local timestamps and SSE live updates.

---

## 5. Prioritized Action Plan

1. **Fix reverse-proxy IP forwarding in Docker (`__main__.py`, `config.py`, `deploy/compose.yaml`):** Expose `AINEG_FORWARDED_ALLOW_IPS` so Caddy's `X-Forwarded-For` is honored inside the container and `/watch/login` rate limiting works per real client IP.
2. **Bound `RateLimiter` memory (`service.py`):** Prune empty keys in `RateLimiter._prune()` to prevent memory growth from arbitrary login usernames.
3. **Sync `README.md` and `README.tr.md`:** Update status (Phases 1–4 complete), remove stale "shared access token" and "v3" references, and add the missing Phase 2/3 tools to the tools table.
4. **Add `ruff` + `mypy` to CI (`.github/workflows/ci.yml`, `pyproject.toml`):** Lock in the codebase's already high code and typing standards.
5. **Performance & structure follow-ups (as usage scales):** Offload `receive_upload` disk writes off the event loop, consolidate `/watch` N+1 queries, and modularize `service.py` / `db.py`.
