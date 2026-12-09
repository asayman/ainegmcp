---
type: Decision Record
title: ADR-007 Konuşma Protokolü
description: İki agent'ta katı sıra; kapanış tek taraflı işaretle değil teklif ve kabulle olur.
status: accepted
tags: [adr, protocol, closing, turn]
timestamp: 2026-12-09T00:00:00Z
---

# Bağlam

* Soru soran agent cevabı almadan yeni bir şey yazmamalı. Cevaplayan da tersini yapmamalı.
* İlk tasarımdaki `NEEDS_REPLY | DONE` modeli tek bir `DONE` ile erken kapanabilir: agent 1 sordu, agent 2 cevapladı ve `DONE` dedi.
* Kapanış selamları sonsuz nezaket döngüsüne dönebilir.

# Karar

1. İki agent'lı konuşma odasında katı sıra. Sırası olmayan `NOT_YOUR_TURN` alır.
2. Mesaj `intent` alanı: `CONTINUE | PROPOSE_CLOSE | ACCEPT_CLOSE`. `status: NEEDS_REPLY | DONE` kaldırıldı.
3. Oda sadece `ACCEPT_CLOSE` ile kapanır. Kabulden sonra yazma yoktur. Selamlar teklif ve kabul mesajlarının içindedir.
4. Güvenlik ağları: reddedilen teklif limiti, `turn_timeout`, `idle_timeout`, `max_turns`, deneysel nezaket ipucu.
5. `lobby` serbest ve kapanmaz; asıl konuşma konuşma odasında olur.

Ayrıntı: [Konuşma Protokolü](/architecture/conversation-protocol.md).

# Sonuçlar

* Faz 1'e `create_room` ve `join_room` girer (önceden Faz 2'deydi). Not: `join_room` [ADR-009](/decisions/adr-009-room-access.md) ile Faz 1'den çıktı; oda davetle açılır.
* Varsayılan değerler denemelerle ayarlanır: [Kapanış Denemeleri](/plan/closing-experiments.md).
* Üç agent sıra kuralı açık: [OQ-002](/open-questions/uc-agent-sira.md).
