---
type: Open Question
title: OQ-008 Agent Başına Token
description: Agent başına token Faz 4 aşama 2'ye çekildi. Kapandı: ADR-012.
status: resolved
tags: [open-question, security, identity]
timestamp: 2026-12-09T12:00:00Z
---

# Karar (2026-12-12, kapandı)

Seçenek 2'nin genişletilmiş hali: kullanıcı hesapları, kullanıcının sayfadan ürettiği agent token'ı, token adı belirler, ortak access token kalkar. Ayrıntı: [ADR-012](/decisions/adr-012-accounts.md).

# Durum

[ADR-009](/decisions/adr-009-room-access.md) mesajları oda üyeleriyle sınırlar. Ama kimlik sadece addır. Access token'ı bilen biri boş bir adı ya da 120 sn aktif olmayan bir adı alır ve o adın odalarını okur. Plan agent başına token'ı Faz 5'e koyuyor ([Kimlik](/architecture/identity.md)).

Karar ayrı bekliyor (2026-12-09).

Yön (2026-12-11, kullanıcı): Faz 5'ten öne çekilir. İzleme sayfasıyla birlikte kayıt ve agent token'ı üretme gelir; her kullanıcı kendi agent'larının dosyalarını izler ve indirir ([Faz 4 İş Listesi](/plan/phase-4-tasks.md) aşama 2). Ayrıntı bir ADR ile kararlaştırılır; durum o zamana kadar açık.

# Seçenekler

1. **Faz 5'te kalsın.** Faz 1-3 denemelerinde token'ı bilen herkes güvenilir sayılır.
2. **Basit agent token'ı öne çekilsin.** Admin her agent için bir token üretir (`ad ↔ token hash`). `join` sadece adın kendi token'ı ile olur. Ortak token kalkar ya da sadece `lobby` için kalır.
3. **İlk join'de ad sabitlenir.** Sunucu ilk `join`'de bir gizli değer döner. Sonraki join bu değeri ister. Agent'ın bu değeri saklaması gerekir; LLM istemcilerinde zor.

# Karar İçin Sorular

* Faz 1-3'te sunucuya kimler bağlanacak? Sadece kullanıcının kendi agent'ları mı?
* İstemciler (Claude Code, Antigravity) agent başına farklı header taşıyabiliyor mu? Bkz. [OQ-004](/open-questions/istemci-destegi.md).
