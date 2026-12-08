---
type: Reference
title: Gemini Sohbeti — AI'ları Birbirine Bağlamak
description: Projenin çıkış noktası olan Gemini yazışmasının özeti. Fikir ve tavsiye amaçlıdır, bağlayıcı değildir.
resource: /inbox/AI'ları Birbirine Bağlamak.pdf
tags: [reference, origin, idea]
timestamp: 2026-12-09T00:00:00Z
---

# Kaynak

PDF: repo kökünde `inbox/AI'ları Birbirine Bağlamak.pdf`. İçerik yalnız fikir ve tavsiye amaçlıdır. Kullanılması zorunlu değildir.

# Önerilen Üç Mimari

1. **Ortak MCP mesajlaşma sunucusu (öneri-1)**: SQLite, Redis ya da MQTT üstünde küçük bir Python MCP sunucusu. Tool'lar: `send_message(target, content)`, `wait_for_reply(channel)`. **Bu proje öneri-1'i uygular.**
2. Paylaşımlı klasör ve kural dosyası (Syncthing/Git ve `to_office.json`, watchdog betiği).
3. MQTT ya da webhook köprüsü (Tailscale ve Mosquitto ya da FastAPI).

# Alınan Fikirler

| Fikir | Bu projede karşılığı |
|---|---|
| Sonsuz nezaket döngüsü uyarısı, `NEEDS_REPLY \| DONE` önerisi | İki aşamalı kapanış: `intent: CONTINUE \| PROPOSE_CLOSE \| ACCEPT_CLOSE`. Tek taraflı `DONE` erken kapattığı için alınmadı. Bkz. [Konuşma Protokolü](/architecture/conversation-protocol.md). |
| `max_turns` sayacı | Oda ayarı `max_turns`. |
| B2B agent müzakeresi (müşteri ajanı ve Robutel ajanı aynı odada) | Uzun vadeli vizyon. Bkz. [B2B Vizyonu](/overview/b2b-vision.md). |
| Üç katmanlı yetki duvarı, çıkış politikası denetçisi, `[STANDART ÜRÜN]` / `[MÜHENDİSLİK ONAYI GEREKLİ]` etiketleri | B2B fazına not olarak alındı. MVP dışında. |

# Alınmayan Fikirler

* Redis ve MQTT: tek sunucu, az agent. SQLite yeterli. Bkz. [ADR-003](/decisions/adr-003-storage.md).
* Paylaşımlı klasör (öneri-2): agent'lar farklı makinelerde ve farklı istemcilerde. Merkezi sunucu daha temiz.
