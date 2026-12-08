---
type: Decision Record
title: ADR-005 Erişim
description: Kayıt ve login yok; sunucu paylaşılan bir Bearer token ile kilitlenir.
status: accepted
tags: [adr, security, access]
timestamp: 2026-12-09T00:00:00Z
---

# Bağlam

İlk etapta login ve kayıt istenmiyor. Ama sunucu internete açık bir VPS'te. Tamamen açık bir mesaj sunucusu kötüye kullanılır.

# Karar

Tek paylaşılan `AINEG_ACCESS_TOKEN`. Kimlik `join` ile verilen addır.

# Sonuçlar

* Kullanıcı deneyimi açısından login yok.
* Token'ı bilen herkes eşit yetkilidir. Faz 5'te agent başına token gelir.
