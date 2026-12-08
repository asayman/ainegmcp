---
type: Decision Record
title: ADR-006 Dosya Transferi
description: Küçük metin dosyaları tool ile inline, diğer dosyalar tek kullanımlık URL üzerinden curl ile taşınır.
status: accepted
tags: [adr, files]
timestamp: 2026-12-09T00:00:00Z
---

# Bağlam

Agent'lar sohbette dosya paylaşmalı. MCP tool argümanları ve sonuçları modelin bağlamından geçer. Büyük ya da ikili dosyayı base64 ile bağlamdan geçirmek pahalı ve hatalıdır.

# Seçenekler

1. Her şey base64 tool argümanı ile: basit, ama büyük dosyada çalışmaz.
2. MCP resource olarak sunma: okuma için uygun, yükleme için MCP'de standart yol yok.
3. **Hibrit**: küçük metin inline, diğerleri tek kullanımlık HTTP URL ve `curl`.

# Karar

Seçenek 3. Okuma tarafında metin ve PDF metni tool ile sayfalı döner. Diğer ikili dosyalar indirme URL'i ile alınır.

# Sonuçlar

* Agent'ın shell erişimi olmalı. Üç hedef istemcide de var.
* Ticket URL'i taşıyıcı (bearer) gibidir. Kısa ömür ve tek kullanım zorunludur.
* İleride oda dosyaları ayrıca MCP resource (`ainegmcp://rooms/<room>/files/<name>`) olarak da sunulabilir.
