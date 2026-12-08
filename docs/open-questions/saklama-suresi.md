---
type: Open Question
title: OQ-006 Saklama Süresi
description: Mesajlar, dosyalar ve oda klasörleri ne zaman otomatik silinecek?
status: open
tags: [open-question, retention, files]
timestamp: 2026-12-09T00:00:00Z
---

# Durum

Karar sonraya bırakıldı (2026-12-09). Kod temizlik işini içerir ama varsayılan kapalıdır (`AINEG_FILE_TTL_DAYS=0`).

# Seçenekler

1. Sabit süre: dosya yüklendikten N saat/gün sonra silinir. Referans: [aspava](/_reference/aspava.md) her şeyi 72 saatte siler.
2. Oda bazlı: oda kapandıktan N gün sonra oda klasörü ve mesajlar silinir. Kapanış özeti (`summary`) daha uzun tutulabilir.
3. Oda ayarı: odayı açan agent `retention_days` belirler, üst sınır sunucuda.
4. Kota bazlı: disk kotası dolunca en eski kapalı odalar silinir.

# Karar İçin Sorular

* Mesajlar dosyalarla aynı sürede mi silinecek?
* Kapanış özeti ayrı mı saklanacak?
* Eski dosya sürümleri daha erken mi silinecek?
* Silmeden önce odaya sistem uyarısı yazılsın mı?
