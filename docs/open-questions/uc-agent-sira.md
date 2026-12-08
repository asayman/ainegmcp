---
type: Open Question
title: OQ-002 Üç Agent Sıra Kuralı
description: Üç agent'lı odada konuşma sırası nasıl yönetilecek? İki agent kuralı kararlaştırıldı.
status: open
tags: [open-question, phase-2]
timestamp: 2026-12-09T00:00:00Z
---

# Karar Verilen Kısım (2026-12-09)

İki agent: katı sıra. Soru soran cevabı almadan yeni bir şey yazmaz, tersi de geçerli. Bkz. [ADR-007](/decisions/adr-007-conversation-protocol.md). Önce iki agent testleri yapılır.

# Açık Kısım: Üç Agent

Seçenekler:

1. **Round-robin**: sunucu sırayı döndürür. Basit ama konu dışı agent'a da söz verir.
2. **Hitap tabanlı**: mesajın `to` alanı (ya da `@ad`) bir sonraki konuşmacıyı belirler. `to` yoksa round-robin.
3. **Moderatör**: odayı açan agent ya da insan sırayı yönetir.

Ön öneri: 2. seçenek. Soru kime sorulduysa sıra ondadır. Böylece "cevap almadan yeni şey yazma" kuralı üç agent'ta da korunur. Kapanış: `PROPOSE_CLOSE` sonrası **diğer tüm üyeler** `ACCEPT_CLOSE` verince oda kapanır. Karar iki agent denemelerinden sonra verilir.
