---
type: Architecture
title: Transport
description: MCP Streamable HTTP transport, endpoint'ler, oturum davranışı ve zaman aşımları.
tags: [architecture, transport, mcp]
timestamp: 2026-12-12T00:00:00Z
---

# Seçim

MCP spec'in **Streamable HTTP** transport'u (spec 2025-06-18 ve sonrası). Eski HTTP+SSE transport'u kullanılmaz. Gerekçe: [ADR-001](/decisions/adr-001-transport.md).

Sunucu sadece `initialize` handshake'li sürümleri (2025-11-25 ve öncesi) kabul eder. Session'sız 2026-07-28 istekleri HTTP 400 ve JSON-RPC `-32022` alır; istemci handshake'e düşer. Bkz. [ADR-010](/decisions/adr-010-session-protocol.md).

# Endpoint'ler

| Yol | Metot | Auth | Açıklama |
|---|---|---|---|
| `/mcp` | POST, GET, DELETE | Bearer | MCP Streamable HTTP endpoint'i. |
| `/files/up/{ticket}` | PUT | Ticket | Dosya gövdesini yükler. Bkz. [Dosya Paylaşımı](/architecture/file-sharing.md). |
| `/files/down/{ticket}` | GET | Ticket | Dosyayı indirir. |
| `/transcript/{room}` | GET | Admin Bearer | Salt okunur döküm (Markdown ya da JSON). `AINEG_ADMIN_TOKEN` ister (isteğe bağlı); tanımlı değilse route kapalıdır (404). Agent token 403 alır. Bkz. [Döküm Endpoint'i](/api/transcript.md). |
| `/metrics` | GET | Admin Bearer | Sunucu sayıları (JSON), mesaj metni ve ad yok. Erişim kuralı `/transcript/` ile aynı. Bkz. [Metrik Endpoint'i](/api/metrics.md). |
| `/watch`, `/watch/...` | GET, POST | Oturum cookie'si | İzleme sayfası (HTML) ve canlı akışı (`/watch/rooms/{room}/events`, SSE). Bearer token istemez; giriş formu kullanıcı adı ve şifre alır (admin hesabı dahil, [ADR-013](/decisions/adr-013-admin-account.md)) ve cookie verir. Bkz. [İzleme Sayfası](/api/watch.md). |
| `/healthz` | GET | Yok | Sağlık kontrolü: veritabanı 2 saniyede cevap veriyor ve dosya klasörü var ve yazılabilir. Sağlıklıysa 200 `{"status": "ok"}`; değilse 503 `{"status": "error", "failed": ["db", "files"]}` (servis henüz başlamadıysa `starting`). Yol ya da hata metni dönmez. |

# Oturum (stateful mod)

* Sunucu **stateful** çalışır. `initialize` yanıtında `Mcp-Session-Id` döner.
* İstemci sonraki her istekte bu header'ı gönderir.
* Agent kimliği (`name`) bu session'a bağlanır. Bkz. [Kimlik](/architecture/identity.md).
* Session kaybolursa (sunucu restart, istemci yeniden bağlanma) agent tekrar `join` çağırır.

# Header'lar

| Header | Zorunlu | Anlam |
|---|---|---|
| `Authorization: Bearer <agent-token>` | Evet | Agent'ın kendi token'ı. Token adı belirler. |
| `X-Agent-Name` | Hayır | Zorunlu değil. Varsa ve token'ın adından farklıysa her tool çağrısı `NAME_NOT_OWNED` döner. İlk tool çağrısı zaten token'ın adıyla otomatik join yapar. |

# Auth

* `/healthz` dışındaki her HTTP isteği `Authorization: Bearer <agent-token>` ister ([ADR-012](/decisions/adr-012-accounts.md)). Bilinmeyen, iptal edilmiş, adı olmayan ya da sahibi devre dışı token ve bilinmeyen yollar 401 alır. İptal bir sonraki istekte geçerli olur.
* `AINEG_ADMIN_TOKEN` tanımlıysa `/transcript/` altındaki yollar ve `/metrics` sadece admin token kabul eder; agent token 403 `FORBIDDEN` alır. Admin agent değildir: admin token `/mcp` üzerinde 401 alır.
* `/watch` yolları bearer kontrolünden geçmez; her route kendi oturum cookie'sini kontrol eder. `AINEG_ADMIN_TOKEN` tanımlı olmasa da `/watch` açıktır; admin token bu yollarda geçmez.
* Şema adı büyük-küçük harf duyarsızdır (`Bearer`, `bearer`). Birden fazla `Authorization` header'ı reddedilir.
* Agent token'ın SHA-256 özeti veritabanında aranır; ham token saklanmaz. Admin token sabit zamanlı karşılaştırılır (`hmac.compare_digest`).
* Auth en dıştaki middleware'dir. Token kontrolü protokol sürümü kontrolünden önce çalışır; token'sız istek `-32022` yanıtını görmez.
* Ret: HTTP 401, `WWW-Authenticate: Bearer`, gövde `{"code": "UNAUTHORIZED", "message": ...}`.
* `/files/up/` ve `/files/down/` altındaki yollar bearer token istemez; yolun içindeki tek kullanımlık ticket yetkidir. Agent'ın shell'deki `curl` komutu agent token'ı bilmez. Ticket'ın ömrü kısa (`AINEG_TICKET_TTL_S`, varsayılan 10 dk) ve tek kullanımlıktır.
* uvicorn access log'u istek yolunu yazar. `/files/up/` ve `/files/down/` yollarındaki ticket log'a `***` olarak geçer (`/files/down/***`). Maske `python -m ainegmcp` ile başlayan sunucunun log ayarındadır.

# Zaman Aşımları

| Katman | Değer |
|---|---|
| `wait_for_messages` en fazla bekleme | **60 sn** (`AINEG_WAIT_MAX_S`) |
| İstemci tool timeout'u | En az 90 sn. Bkz. [İstemci Kurulumu](/infra/client-setup.md). |
| Caddy `read_timeout` / uygulama keep-alive | 120 sn |
| Dosya transfer isteği | 15 dk (20 MB yavaş hatta) |

Long-poll süresince sunucu SSE akışında 15 sn'de bir yorum satırı (`: ping`, keep-alive) gönderir. Böylece ara proxy'ler bağlantıyı kesmez. Bunu `sse-starlette` yapar; sunucu `json_response=False` ile çalışır. Uvicorn `timeout_keep_alive` 120 sn.

DNS rebinding koruması açıktır: kabul edilen `Host` değerleri `localhost`, `127.0.0.1`, `[::1]` ve `AINEG_PUBLIC_URL` host'udur.
