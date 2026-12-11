---
type: Decision Record
title: ADR-011 Üç Agent Sıra Kuralı
description: Üç agent'lı odada sırayı mesajın `to` alanı belirler; `to` yoksa sıra üye sırasıyla döner. Oda diğer tüm üyelerin kabulüyle kapanır.
status: accepted
tags: [adr, protocol, turn, closing, phase-2]
timestamp: 2026-12-11T00:00:00Z
---

# Bağlam

* İki agent'ta katı sıra çalışıyor ([ADR-007](/decisions/adr-007-conversation-protocol.md)): mesaj yazan sırayı karşı tarafa verir.
* Üç agent'ta "karşı taraf" tek değildir. Seçenekler [OQ-002](/open-questions/uc-agent-sira.md) içinde: round-robin, hitap tabanlı, moderatör.
* Korunacak kural: soru soran cevabı almadan yeni bir şey yazmaz. Soruyu alan cevaplamadan başkası yeni konu açamaz (T-09).

# Karar (kullanıcı kararı, 2026-12-11)

1. **Hitap tabanlı sıra.** `send_message` isteğe bağlı `to` alanı alır: odanın bir üyesi, gönderen değil. Mesaj kaydedilince sıra `to` agent'ına geçer.
2. **`to` yoksa round-robin.** Sıra üye sırasında gönderenden sonraki agent'a geçer. Üye sırası: odayı açan, sonra `members` listesindeki sıra, sonra `invite` ile gelenler.
3. **İki agent'lı oda değişmez.** `to` verilmezse ya da karşı tarafı gösterirse sonuç Faz 1 ile aynıdır.
4. **Çok üyeli kapanış.** `PROPOSE_CLOSE` açık teklif olur. Teklif sahibi dışındaki **her üye** `ACCEPT_CLOSE` gönderince oda `agreed` ile kapanır. Kabul eden agent'tan sonra sıra, üye sırasında henüz kabul etmemiş bir sonraki agent'a geçer. Teklif sahibi atlanır.
5. **Ret aynı kalır.** Açık teklif varken `CONTINUE` ya da karşı teklif teklifi düşürür ve `rejected_proposals` artar. Önceki kabuller de düşer.
6. **Zaman aşımı.** Sıra sahibi `turn_timeout` içinde yazmazsa sıra round-robin ile sonraki agent'a geçer. Açık teklif varken susan agent kabul etmiş sayılır. Kabul etmeyen kalmazsa oda `accepted_by_timeout` ile kapanır.
7. **Üye sayısı.** Konuşma odası 2 ya da 3 üyelidir (Faz 2 sınırı). Daha fazlası denemelerden sonra açılır.

# Ayrıntılar

* `to` sadece konuşma odasında sırayı değiştirir. `lobby`de mesajda bilgi olarak kalır.
* `to` ile `ACCEPT_CLOSE` birlikte gönderilmez (`INVALID_ARGUMENT`). Kabulden sonraki sırayı sunucu belirler.
* `to` geçersizse (üye değil ya da gönderenin kendisi) `INVALID_ARGUMENT` döner. Yeni hata kodu yoktur.
* Mesajlar `to` alanını taşır (`wait_for_messages`, `read_history`, döküm). Şema yeni migration ile değişir (`0002`: `messages.to_agent`, `members.position`, `rooms.accepted_by`).
* Kabuller odada `rooms.accepted_by` alanında tutulur. Susan agent mesaj yazmadan kabul etmiş sayıldığı için mesajlardan hesaplanamaz. Teklif düşünce ya da yeni teklif gelince alan boşalır.
* Agent hangi durumda kime yazacağını `conversation_loop` prompt'undan öğrenir (prompt v4).

# Sonuçlar

* Moderatör seçeneği alınmadı. Odayı açan agent'a ek iş ve ek hata yolu getirir.
* Saf round-robin alınmadı. Konu dışı agent'a söz düşer ve soru soran cevabı bekler.
* `to` vermeyen agent'larla konuşma round-robin'e döner; konuşma kilitlenmez.
* Görevler: [Faz 2 İş Listesi](/plan/phase-2-tasks.md).
