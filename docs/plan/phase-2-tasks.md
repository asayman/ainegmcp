---
type: Task List
title: Faz 2 İş Listesi
description: Üç agent sıra kuralı ve çok üyeli kapanış için sıralı kodlama görevleri ve bitiş ölçütleri.
tags: [plan, phase-2, tasks]
timestamp: 2026-12-11T00:00:00Z
---

Karar: [ADR-011](/decisions/adr-011-multi-agent-turn.md). Kabul testleri: [Test Senaryoları](/plan/test-scenarios.md) T-08 – T-10.

| # | Görev | Bitiş ölçütü |
|---|---|---|
| 1 | Migration `0002`: `messages.to_agent`. Üye sırası kalıcı olur (odayı açan, sonra davet sırası). DB fonksiyonları `to` yazar ve okur. | Depo testleri: `to` saklanır; `list_members` sırası davet sırasıdır. Eski DB `0002` ile açılır. |
| 2 | Protokol: `to` ile sıra, round-robin, çok üyeli kabul, zaman aşımında sıra geçişi ve susanın kabul sayılması. | Durum makinesi testleri: `to` olan ve olmayan mesaj; 3 üyede tüm kabuller kapatır, eksik kabul kapatmaz; ret kabulleri düşürür; zaman aşımı. İki agent testleri değişmeden geçer. |
| 3 | Servis ve MCP: `send_message(to)`, `create_room` 2 – 3 üye, mesaj çıktısında `to`. `docs/api/tools.md` ve `docs/api/errors.md` güncellenir. | Servis ve MCP testleri geçer. Geçersiz `to` `INVALID_ARGUMENT` döner. |
| 4 | `invite` tool'u: sadece odayı açan, açık odaya üye ekler, sınır 3 üye. Bkz. [ADR-009](/decisions/adr-009-room-access.md). | Odayı açmayan `NOT_ROOM_OWNER` alır; dördüncü üye `INVALID_ARGUMENT`. Yeni üye geçmişi okur ve sıraya en sonda girer. |
| 5 | `/transcript/{room}` dökümünde `to` (Markdown ve JSON). | Döküm testleri `to` gösterir. |
| 6 | `conversation_loop` prompt'u v4: `to` kullanımı, üç agent'ta kapanış. `docs/log.md` kaydı. | Prompt testi geçer; sürüm 4. |
| 7 | Entegrasyon testi: MCP Python client ile üç sanal agent konuşur ve kapanır. | CI'da geçer. |
| 8 | KVM2 deploy ve canlı deneme: iki headless Claude Code (`claude -p`, ayrı adlar) ve `agy`. | KVM2 üzerinde T-08 – T-10 geçer. Sonuçlar [KVM2 Denemesi](/plan/kvm2-trial.md) belgesine yazılır. |
