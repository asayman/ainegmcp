---
type: Decision Record
title: ADR-010 Session'lı Protokol Sürümleri
description: MCP SDK 2.x kullanılır ama sunucu sadece session'lı (initialize handshake) protokol sürümlerini kabul eder; 2026-07-28 istekleri reddedilir.
status: accepted
tags: [adr, transport, mcp, identity]
timestamp: 2026-12-09T21:00:00Z
---

# Bağlam

* Kurulu `mcp` SDK 2.x. Bu sürümde FastMCP'nin adı `MCPServer` oldu (`mcp.server.mcpserver`).
* SDK 2.x, MCP 2026-07-28 protokolünü de sunar. Bu protokolde `initialize` handshake ve `Mcp-Session-Id` yoktur. Her istek kendi başınadır.
* Kimlik tasarımı agent adını MCP session'a bağlar ([Kimlik](/architecture/identity.md)). Session olmayınca `join` sonraki çağrılara taşınmaz.
* SDK istemcisi `auto` modda önce 2026-07-28 ile `server/discover` dener. Sunucu `-32022 UNSUPPORTED_PROTOCOL_VERSION` hatasını sadece eski sürümleri listeleyerek dönerse istemci `initialize` handshake'e düşer.

# Seçenekler

| Seçenek | Artı | Eksi |
|---|---|---|
| **Sadece session'lı sürümler** | Kimlik tasarımı değişmez. Az kod. | Sadece 2026-07-28 konuşan bir istemci bağlanamaz. |
| İkisini de destekle | Yeni istemciler doğrudan bağlanır. | Session'sız istemci için `X-Agent-Name` zorunlu olur; header'ı bilen herkes o adla yazar. Kimlik belgesi ve yeni ADR gerekir. |
| `mcp<2` sabitle | Yeni protokol hiç tanınmaz. | Eski SDK'ya bağlanılır, sonra geçiş işi çıkar. |

# Karar (kullanıcı, 2026-12-09)

Sadece session'lı sürümler. `mcp` 2.x kalır. `app.py` içindeki `HandshakeOnly` ara katmanı, `MCP-Protocol-Version` header'ı handshake sürümlerinden biri olmayan `/mcp` isteklerine HTTP 400 ve JSON-RPC `-32022` döner. `data.supported` sadece handshake sürümlerini listeler (2025-11-25 ve öncesi).

# Sonuçlar

* Sunucu stateful çalışır, `json_response=False` (SSE). `sse-starlette` uzun beklemede 15 sn'de bir `: ping` gönderir.
* Gerçek istemcilerin (Claude Code, Antigravity IDE, `agy` CLI) handshake'e düştüğü Görev 13 ve 15'te doğrulandı. Düşmeyen istemci çıkarsa bu karar yeniden açılır.
