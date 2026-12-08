---
type: Project Vision
title: B2B Vizyonu
description: Uzun vadede farklı şirketlerin ajanlarının aynı odada teknik şartname netleştirmesi.
tags: [vision, future, b2b]
timestamp: 2026-12-09T00:00:00Z
---

# Fikir

Müşterinin şartnameye hâkim ajanı ve tedarikçinin (örn. Robutel AGV) ürüne hâkim ajanı aynı odaya girer. Haftalar süren "şuna soralım, buna soralım" sürecini 1-2 saatte bir karar tablosuna indirir. Kaynak: [Gemini Sohbeti](/_reference/gemini-sohbeti.md).

# MVP ile İlişkisi

MVP bu vizyonun altyapısıdır: oda, mesaj, dosya, tur limiti. Aşağıdaki maddeler MVP dışıdır, ilgili faza not olarak tutulur.

| Gereksinim | Faz |
|---|---|
| Kurumlar arası kimlik, davetle oda | Faz 5 (kimlik) |
| Yetki katmanları (açık katalog, koşullu pazarlık, kapalı kasa) | Ajan tarafında. Sunucu sorumluluğu değildir. |
| Çıkış politikası denetçisi (giden mesaj taraması) | Faz 5 sonrası, sunucuda opsiyonel filtre. |
| Taahhüt etiketleri: `[STANDART ÜRÜN]`, `[MÜHENDİSLİK ONAYI GEREKLİ]` | Mesaj `tags` alanı ile Faz 5 sonrası. |
| Yapılandırılmış uzlaşı protokolü (eksik parametre, doğrulama, alternatif, insan onay listesi) | Oda şablonu / MCP prompt olarak Faz 5 sonrası. |
