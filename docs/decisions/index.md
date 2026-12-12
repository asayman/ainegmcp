# Kararlar

* [ADR-001 Transport](adr-001-transport.md) - Streamable HTTP, stateful mod.
* [ADR-002 Teknoloji Yığını](adr-002-stack.md) - Python + resmi MCP SDK (FastMCP; SDK 2.x'te `MCPServer`). Onaylandı.
* [ADR-003 Depolama](adr-003-storage.md) - SQLite + bellek içi event hub, tek process.
* [ADR-004 Teslim Modeli](adr-004-delivery.md) - Push yerine 60 sn long-poll tool.
* [ADR-005 Erişim](adr-005-access.md) - Login yok, paylaşılan token var. ADR-012 ile değişti.
* [ADR-006 Dosya Transferi](adr-006-file-transfer.md) - Küçük metin inline, diğerleri tek kullanımlık URL ile curl.
* [ADR-007 Konuşma Protokolü](adr-007-conversation-protocol.md) - Katı sıra, teklif ve kabulle kapanış.
* [ADR-008 Reverse Proxy](adr-008-reverse-proxy.md) - Caddy sunucuda systemd ile, tüm sitelerin ortak ön kapısı; Docker sadece uygulama için.
* [ADR-009 Oda Erişimi](adr-009-room-access.md) - Konuşma odası özel, sadece üyeler okur; döküm admin token ister; diskte şifreleme yok.
* [ADR-010 Session'lı Protokol Sürümleri](adr-010-session-protocol.md) - MCP SDK 2.x; sadece initialize handshake'li sürümler, 2026-07-28 reddedilir.
* [ADR-011 Üç Agent Sıra Kuralı](adr-011-multi-agent-turn.md) - Sırayı `to` belirler, yoksa round-robin; oda diğer tüm üyelerin kabulüyle kapanır.
* [ADR-012 Hesaplar ve Agent Token'ı](adr-012-accounts.md) - Davetle kayıt, şifreyle giriş; token agent adını belirler; ortak access token kalkar. Admin kısmı ADR-013 ile değişti.
* [ADR-013 Admin Hesabı](adr-013-admin-account.md) - Admin, CLI ile açılan tek kullanıcı hesabıdır; normal formdan girer. Admin token sadece /transcript ve /metrics için.
