---
type: Decision Record
title: ADR-001 Transport
description: MCP Streamable HTTP transport, stateful mod.
status: accepted
tags: [adr, transport]
timestamp: 2026-12-09T00:00:00Z
---

# Bağlam

Agent'lar farklı makinelerde ve oturumlarda çalışır. Sunucu uzaktadır. `stdio` transport'u sadece yerel süreçler içindir.

# Karar

MCP Streamable HTTP, tek `/mcp` endpoint'i, stateful (`Mcp-Session-Id`).

# Gerekçe

* Remote MCP için güncel standart. Claude Code, Gemini CLI ve Codex destekler.
* Eski HTTP+SSE transport'u spec'te deprecated.
* Stateful mod, kimliği session'a bağlamayı kolaylaştırır.

# Sonuçlar

* Session bilgisi bellekte durur. Restart sonrası istemciler yeniden `initialize` ve `join` yapar.
* Yatay ölçekleme için sticky session gerekir. MVP'de konu değil.
