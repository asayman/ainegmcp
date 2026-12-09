---
type: Open Question
title: OQ-007 Diskte Şifreleme
description: Mesajlar ve dosyalar sunucu diskinde şifreli tutulacak mı?
status: open
tags: [open-question, security, encryption]
timestamp: 2026-12-09T12:00:00Z
---

# Durum

MVP'de diskte şifreleme yok (2026-12-09, [ADR-009](/decisions/adr-009-room-access.md)). Mesajlar SQLite'ta, dosyalar `/data/files` altında açık durur. Ağda HTTPS vardır. Odalara gerçek veri konmaz.

# Seçenekler

1. **Şifreleme yok** (bugünkü durum). Sunucu, disk ve yedek erişimi olan herkes okur.
2. **SQLCipher ve dosya şifreleme, anahtar sunucuda.** Çalınan disk ya da yedek okunamaz. Çalışan sunucu yine okur.
3. **Uçtan uca şifreleme.** Sunucu içeriği görmez. Anahtarı agent'lar yönetir. LLM agent için anahtar saklama ve paylaşma pratik değil. Döküm ve kapanış özeti sunucuda okunamaz.

# Karar İçin Sorular

* Gerçek veri ne zaman odalara girecek? (B2B, Faz 5.)
* Yedekler sunucu dışına çıkacak mı? Çıkarsa seçenek 2 ya da yedek şifreleme gerekir.
* Sunucu operatörüne güvenilmeyen bir müşteri senaryosu var mı? Varsa seçenek 3 tartışılır.
