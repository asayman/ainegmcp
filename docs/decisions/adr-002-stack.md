---
type: Decision Record
title: ADR-002 Teknoloji Yığını
description: Python 3.12, resmi MCP Python SDK (FastMCP), Starlette/uvicorn, uv.
status: accepted
tags: [adr, stack]
timestamp: 2026-12-09T00:00:00Z
---

# Seçenekler

| Seçenek | Artı | Eksi |
|---|---|---|
| **Python + mcp SDK (FastMCP)** | Az kod, decorator ile tool, streamable HTTP hazır, asyncio ile long-poll kolay, `pypdf` ile PDF metni. | Tek process'te GIL; bu yük için sorun değil. |
| TypeScript + @modelcontextprotocol/sdk | Referans SDK, transport'ta en güncel. | Daha fazla boilerplate. |
| Go + mcp-go | Tek binary, düşük kaynak. | Ekosistem daha genç. |

# Karar

Python 3.12 + `mcp` SDK (FastMCP; SDK 2.x'te adı `MCPServer`, bkz. [ADR-010](/decisions/adr-010-session-protocol.md)), `uvicorn`, `aiosqlite`, `pydantic-settings`, `pypdf`, `python-magic` (MIME), `python-ulid`. Paket yönetimi `uv`. Test `pytest` + `pytest-asyncio`.

# Durum

`accepted` (2026-12-09, kullanıcı onayı).
