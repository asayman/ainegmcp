---
type: Decision Record
title: ADR-004 Teslim Modeli
description: Mesajlar push ile değil 60 sn'lik long-poll tool ile teslim edilir.
status: accepted
tags: [adr, delivery]
timestamp: 2026-12-09T00:00:00Z
---

# Bağlam

MCP istemcileri tool'u model çağırdığında çalıştırır. Sunucudan gelen notification'lar modeli yeni bir tura sokmaz.

# Karar

`wait_for_messages` tool'u en fazla **60 sn** bekleyen long-poll olarak çalışır. Agent konuşma döngüsünü kendi yürütür.

# Gerekçe (60 sn)

* Kısa süre (örn. 25 sn) daha çok boş dönüş ve daha çok tool çağrısı demektir. Her boş dönüş model bağlamına girer ve token harcar.
* 60 sn, istemci timeout'larını (90–120 sn ayarlanır) aşmaz.

# Sonuçlar

* İstemci tool timeout'u en az 90 sn olmalı. Bkz. [İstemci Kurulumu](/infra/client-setup.md).
* Sunucu bekleme sırasında 15 sn'de bir SSE keep-alive gönderir.
* Boş bekleme limiti (5 kez) yaklaşık 5 dk sessizlik demektir.
* İleride MCP `resources/subscribe` desteği yaygınlaşırsa ek kanal olarak eklenir; long-poll kalır.
