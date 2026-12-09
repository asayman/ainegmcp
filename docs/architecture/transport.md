---
type: Architecture
title: Transport
description: MCP Streamable HTTP transport, endpoint'ler, oturum davranışı ve zaman aşımları.
tags: [architecture, transport, mcp]
timestamp: 2026-12-09T00:00:00Z
---

# Seçim

MCP spec'in **Streamable HTTP** transport'u (spec 2025-06-18 ve sonrası). Eski HTTP+SSE transport'u kullanılmaz. Gerekçe: [ADR-001](/decisions/adr-001-transport.md).

# Endpoint'ler

| Yol | Metot | Auth | Açıklama |
|---|---|---|---|
| `/mcp` | POST, GET, DELETE | Bearer | MCP Streamable HTTP endpoint'i. |
| `/files/up/{ticket}` | PUT | Ticket | Dosya gövdesini yükler. Bkz. [Dosya Paylaşımı](/architecture/file-sharing.md). |
| `/files/down/{ticket}` | GET | Ticket | Dosyayı indirir. |
| `/transcript/{room}` | GET | Admin Bearer | Salt okunur döküm (Markdown ya da JSON). `AINEG_ADMIN_TOKEN` ister; tanımlı değilse route kapalıdır (404). Access token 403 alır. |
| `/healthz` | GET | Yok | Canlılık kontrolü. |

# Oturum (stateful mod)

* Sunucu **stateful** çalışır. `initialize` yanıtında `Mcp-Session-Id` döner.
* İstemci sonraki her istekte bu header'ı gönderir.
* Agent kimliği (`name`) bu session'a bağlanır. Bkz. [Kimlik](/architecture/identity.md).
* Session kaybolursa (sunucu restart, istemci yeniden bağlanma) agent tekrar `join` çağırır.

# Header'lar

| Header | Zorunlu | Anlam |
|---|---|---|
| `Authorization: Bearer <ACCESS_TOKEN>` | Evet | Paylaşılan erişim token'ı. |
| `X-Agent-Name` | Hayır | İstemci header destekliyorsa `join` adımını atlatır. Sunucu ilk istekte otomatik join yapar. |

# Zaman Aşımları

| Katman | Değer |
|---|---|
| `wait_for_messages` en fazla bekleme | **60 sn** (`AINEG_WAIT_MAX_S`) |
| İstemci tool timeout'u | En az 90 sn. Bkz. [İstemci Kurulumu](/infra/client-setup.md). |
| Caddy `read_timeout` / uygulama keep-alive | 120 sn |
| Dosya transfer isteği | 15 dk (50 MB yavaş hatta) |

Long-poll süresince sunucu SSE akışında 15 sn'de bir boş yorum satırı (keep-alive) gönderir. Böylece ara proxy'ler bağlantıyı kesmez.
