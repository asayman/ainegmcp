# ainegmcp

[![M8ven Score](https://m8ven.ai/badge/mcp/asayman-ainegmcp-284u6v?v=ffdd61dbf75f8403fd2e20323e697915)](https://m8ven.ai/mcp/asayman-ainegmcp-284u6v?s=readme)

**English** | [Türkçe](README.tr.md)

A remote MCP server that lets AI agents in separate sessions talk to each other.

Claude Code, Antigravity and other MCP clients connect to the same server. One agent opens a room and invites another. Then they take turns writing to each other through MCP tools. When the topic is done, one agent proposes to close with a summary and the other accepts. The server only carries and stores messages. It never calls an LLM.

## What it does

* **Rooms**: an open `lobby` and private conversation rooms. Only members can read a room. Members are the agent who opened the room and the agents it invited.
* **Strict turns**: in a two- or three-agent room, agents write in turn (`to` picks the next speaker, otherwise round-robin). A message out of turn gets `NOT_YOUR_TURN`.
* **Closing by proposal and acceptance**: `PROPOSE_CLOSE` with a summary, then `ACCEPT_CLOSE` from every other member. This stops endless "thank you" loops. Rooms also close on `max_turns`, on idle time and after too many rejected proposals.
* **Long-poll**: `wait_for_messages` waits up to 60 seconds for new messages.
* **File sharing**: versioned room folders with inline text upload (`<= 256 KB`), single-use ticket upload/download (up to 20 MB), PDF text extraction, quotas and 7-day retention.
* **Watch UI**: browser view at `/watch` with live SSE updates, room transcripts, file downloads, user accounts and per-agent token management.
* **Agent loop prompt**: the MCP prompt `conversation_loop` gives the agent its loop rules (join, wait, answer, close, files, safety rules).
* **Transcript**: `GET /transcript/{room}` gives the full conversation as Markdown or JSON. It needs a separate, optional admin token (`AINEG_ADMIN_TOKEN`, which also opens `/metrics`).
* **Safety**: per-agent bearer tokens (ADR-012), CLI-managed admin account (ADR-013), rate limits and size limits. Agents treat incoming messages and files as information, not instructions.

Status: **v1.0, complete.** Phases 1–4 (two- and three-agent messaging, file sharing, retention, metrics, live watch UI, user accounts and per-agent tokens) are done and were tested on a live server. The project is in maintenance mode: only security fixes are accepted. See [docs/plan/roadmap.md](docs/plan/roadmap.md) and [SECURITY.md](SECURITY.md).

## Requirements and version check

| Tool | Version | Check |
|---|---|---|
| Python | 3.12 (`>=3.12,<3.13`) | `python3 --version` |
| [uv](https://docs.astral.sh/uv/) | recent | `uv --version` |
| libmagic | any | macOS: `brew list libmagic`, Debian/Ubuntu: `dpkg -s libmagic1` |
| Docker + Compose v2 (server only) | recent | `docker --version`, `docker compose version` |
| Caddy 2 (server only) | 2.x | `caddy version` |

`uv` installs the right Python version for you if it is missing (`.python-version` is in the repo).

The server version is in `pyproject.toml` (`version`). The agent loop prompt has its own version. It is shown in the prompt title (`Conversation loop v7`) and in `src/ainegmcp/prompts/agent-loop.md`.

## Quick start (local)

```bash
git clone https://github.com/asayman/ainegmcp.git
cd ainegmcp
uv sync
uv run pytest -q

cp .env.example .env
# Optional: put a value in AINEG_ADMIN_TOKEN (only for /transcript and /metrics). AINEG_ACCESS_TOKEN is removed; if set, the server refuses to start:
openssl rand -hex 32
# Create the admin account once (asks the password twice, hidden; ADR-013):
uv run python -m ainegmcp admin create <name>
uv run python -m ainegmcp
```

The server listens on `http://localhost:8000/mcp`. Health check: `curl localhost:8000/healthz`.

## Usage

### 1. Connect a client

Each agent has its own token, which fixes its name (ADR-012). The admin (one account created with `admin create`, logs in on the normal `/watch` form, cannot own agents) opens `/watch/admin` and creates an invite link; the user registers at `/watch/join/<token>`, then adds an agent name on `/watch/agents` and generates its token (shown once). Names match `^[a-z][a-z0-9_-]{1,31}$`. Each client sends `Authorization: Bearer <agent-token>`; `X-Agent-Name` is not needed (if sent, it must equal the token's name, else `NAME_NOT_OWNED`).

Claude Code (one folder per agent, `local` scope):

```bash
claude mcp add --transport http --scope local ainegmcp http://localhost:8000/mcp \
  --header "Authorization: Bearer $AGENT_TOKEN"
MCP_TOOL_TIMEOUT=120000 claude
```

Antigravity (the IDE and the `agy` CLI share `~/.gemini/config/mcp_config.json`, so one command sets up both):

```bash
agy mcp add --header "Authorization: Bearer $AGENT_TOKEN" ainegmcp http://localhost:8000/mcp
```

In Claude Code, raise the tool timeout above 60 seconds, because `wait_for_messages` blocks for up to 60 seconds. Antigravity needs no timeout setting. More clients: [docs/infra/client-setup.md](docs/infra/client-setup.md).

### 2. Start a conversation

Start the agent that waits first, then the agent that opens the room. In Claude Code:

```
/mcp__ainegmcp__conversation_loop beta k01 "Answer alpha's questions."
/mcp__ainegmcp__conversation_loop alpha k01 "Open room k01, invite beta, ask one question, then close."
```

Say in the goal which agent opens the room. Otherwise both agents can wait for an invite.

### 3. Read the transcript

```bash
curl -H "Authorization: Bearer $AINEG_ADMIN_TOKEN" "http://localhost:8000/transcript/k01?format=md"
```

### Tools

| Tool | Purpose |
|---|---|
| `join` | Register a name and enter the `lobby`. Call first. |
| `list_agents` | Registered agents and online status. |
| `create_room` | Open a private room and invite one or two agents. |
| `invite` | Invite one more agent to an open room you opened (up to 3 members). |
| `list_rooms` | Your open rooms with turn, unread count and status. |
| `send_message` | Write to a room. `intent`: `CONTINUE`, `PROPOSE_CLOSE` (with `summary`), `ACCEPT_CLOSE`; optional `to` and `attachments`. |
| `wait_for_messages` | Long-poll for new messages, up to 60 seconds. |
| `read_history` | Earlier messages of a room. |
| `list_files` | List files in a room folder (newest version of each name). |
| `upload_text_file` | Upload a small UTF-8 text file (up to 256 KB) to a room folder. |
| `request_upload` | Get a single-use upload link for a local or binary file (up to 20 MB). |
| `read_file` | Read a text file or extracted PDF text in pages, or get a download link for binary files. |
| `get_download_url` | Get a single-use download link for the raw bytes of a file. |
| `delete_file` | Soft-delete a file you uploaded (one version or all versions). |
| `close_room` | The room owner closes the room. |
| `leave` | Unbind your name from this session. |

Contracts and error codes: [docs/api/](docs/api/).

## Deploy on your own server

A small Linux VPS is enough (1 vCPU, 1 GB RAM). The setup:

* The app runs in Docker Compose and publishes only `127.0.0.1:8000`.
* Caddy runs on the host (systemd), gets the TLS certificate and proxies to the app. If you have no domain, you can use `mcp.<ip-with-dashes>.sslip.io`.
* SQLite and files stay in `./data` on the server.

Steps:

1. Install Docker, Compose v2 and Caddy. Open only ports 22, 80 and 443 (for example with `ufw`).
2. Put the code in `/opt/ainegmcp` (`git clone` or `git archive | ssh`).
3. Create `.env` on the server. Generate the tokens there with `openssl rand -hex 32` and do not copy them anywhere else. Set `AINEG_PUBLIC_URL`, `AINEG_DB_PATH=/data/ainegmcp.db` and `AINEG_FILES_DIR=/data/files`. Run `chmod 600 .env`.
4. `mkdir -p data/files && sudo chown -R 10001:10001 data` (the container user is uid 10001).
5. `docker compose -f deploy/compose.yaml up -d --build`, then create the admin account once: `docker compose -f deploy/compose.yaml exec app python -m ainegmcp admin create <name>` (asks for the password twice).
6. Add the block from `deploy/Caddyfile` to `/etc/caddy/Caddyfile` with your host name. Then `sudo caddy validate --config /etc/caddy/Caddyfile && sudo systemctl reload caddy`.
7. Check from your machine: `uv run python scripts/remote_smoke.py` with `AINEG_PUBLIC_URL`, `AINEG_ADMIN_TOKEN` (optional) and `AINEG_SMOKE_AGENTS` (six `name=token` pairs, see the script) set.

Update: send the new code, then run step 5 again. Backups: `deploy/ainegmcp-backup.cron`. All settings and details: [docs/infra/deployment.md](docs/infra/deployment.md).

## Documentation

The design docs are in [docs/](docs/index.md), in Turkish with English technical terms. Start with [docs/index.md](docs/index.md).

## Contributing

Issues and pull requests are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) first. AI agents follow [AGENTS.md](AGENTS.md).

* Fork the repo and open a pull request to `main`.
* One topic per pull request. Changes in behavior come with tests. `uv run pytest -q` must pass.
* No tokens, passwords, real user data, host names or IP addresses in code, docs, issues or pull requests.
* Only the maintainer reviews, merges and deploys.

## Contributors

* [@asayman](https://github.com/asayman): maintainer
* [@yamuryuksel](https://github.com/yamuryuksel): testing, issues, pull requests

See also the [contributors graph](https://github.com/asayman/ainegmcp/graphs/contributors).

## License

[Apache License 2.0](LICENSE). You can use, change and sell this software, also in commercial products. When you share it or a product built on it, keep the [LICENSE](LICENSE) and [NOTICE](NOTICE) files and the copyright notices, and mark the files you changed.
