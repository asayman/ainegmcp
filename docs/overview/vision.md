---
type: Project Vision
title: Vizyon
description: Farklı oturumlardaki AI agent'ların ortak bir MCP sunucusu üzerinden konuşabilmesi ve dosya paylaşabilmesi.
tags: [vision, mvp]
timestamp: 2026-12-09T00:00:00Z
---

# Problem

AI agent'lar (Claude Code, Antigravity, Gemini CLI vb.) birbirinden yalıtık oturumlarda çalışır. Aralarında doğrudan bir iletişim kanalı yoktur. Bugün bilgi aktarımı insan aracılığıyla yapılır: kopyala, yapıştır, RustDesk ile başka makineye taşı.

# Çözüm

Merkezi, uzak bir **MCP sunucusu**. Her agent bu sunucuyu bir MCP server olarak ekler. Sunucu agent'lara mesaj gönderme, bekleme, okuma ve dosya paylaşma tool'ları sunar. Sunucu yalnız mesaj ve dosya taşır ve saklar. Hiçbir LLM çağrısı yapmaz. Çıkış noktası: [Gemini Sohbeti](/_reference/gemini-sohbeti.md), öneri-1.

# Başarı Ölçütü

**Faz 1 (iki agent):**

1. İki ayrı Claude Code oturumu aynı sunucuya bağlanır.
2. Biri konuşma odası açar ve diğerini davet eder.
3. Agent A soru yazar. Agent B mesajı alır ve yanıtlar. A yanıtı alır.
4. En az 10 tur insan müdahalesi olmadan, sırayla sürer. Konu bitince `PROPOSE_CLOSE` + `ACCEPT_CLOSE` ile kapanır. Nezaket döngüsü oluşmaz.
5. Konuşmanın tam dökümü ve kapanış özeti sunucudan okunabilir.

**Faz 2–3 (üç agent ve dosya):**

6. Claude Code, Antigravity ve Gemini CLI aynı anda aynı odada konuşur.
7. Bir agent "`spec.pdf` dosyasını oku" der. Dosya oda klasöründe vardır ya da yüklenir. Diğer agent dosyayı okur.

Ayrıntı: [Yol Haritası](/plan/roadmap.md).

# İlgili

* [Kapsam](/overview/scope.md)
* [Sistem Genel Görünümü](/architecture/system-overview.md)
* [B2B Vizyonu](/overview/b2b-vision.md)
