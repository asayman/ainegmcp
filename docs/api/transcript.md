---
type: HTTP Endpoint Contract
title: Döküm Endpoint'i
description: /transcript/{room} için erişim kuralları, Markdown ve JSON biçimi.
tags: [api, transcript, http]
timestamp: 2026-12-12T00:00:00Z
---

# Amaç

İnsan admin'in bir odanın tam konuşmasını ve kapanış özetini okuması. JSON biçimi `scripts/closing_report.py` betiğinin girdisidir ([Kapanış Denemeleri](/plan/closing-experiments.md)). Erişim kararı: [ADR-009](/decisions/adr-009-room-access.md).

# İstek

`GET /transcript/{room}?format=md|json`

* `format` verilmezse `md`.
* Header: `Authorization: Bearer <AINEG_ADMIN_TOKEN>`.

# Erişim

| Durum | Yanıt |
|---|---|
| `AINEG_ADMIN_TOKEN` tanımsız (isteğe bağlıdır) | Route yok. Agent token ile 404, token'sız 401 (her bilinmeyen yol gibi). |
| Admin token | 200 |
| Agent token | 403 `FORBIDDEN` |
| Token yok ya da yanlış | 401 `UNAUTHORIZED` |
| Admin token ile `/mcp` | 401. Admin token sadece döküm ve `/metrics` içindir; `/watch` girişi hesapla yapılır ([ADR-013](/decisions/adr-013-admin-account.md)). |

Kontrolü auth middleware yapar. Bkz. [Transport](/architecture/transport.md).

# Hatalar

| HTTP | Kod | Sebep |
|---|---|---|
| 400 | `INVALID_ARGUMENT` | `format` `md` ya da `json` değil. |
| 404 | `ROOM_NOT_FOUND` | Oda yok. |

Admin her odayı okur, `lobby` dahil. Üyelik kontrolü yoktur.

# Yanıt başlıkları

`Cache-Control: no-store`, `X-Content-Type-Options: nosniff`. Markdown için `text/markdown; charset=utf-8`.

# JSON

Kapanış alanları başta gelir:

| Alan | Açıklama |
|---|---|
| `version` | Döküm biçiminin sürümü. Şu an `1`. Var olan bir alan değişir ya da kalkarsa artar; yeni alan eklemek artırmaz. |
| `room`, `status`, `closed_reason`, `summary` | Oda adı ve kapanış durumu. Açık odada `closed_reason` ve `summary` `null`. |
| `closed_at`, `purged_at` | Kapanış anı ve saklama işinin mesajları ve dosyaları sildiği an (Faz 4). Silinmiş odada `messages` boştur; `turns` silme anındaki sayıdır. Markdown biçimi "Closing" bölümünde silme anını gösterir. |
| `topic`, `kind`, `created_by`, `created_at` | Oda bilgisi. |
| `members` | Üye adları, katılma sırasıyla. |
| `turns`, `max_turns` | `kind=text` mesaj sayısı ve limit. |
| `rejected_proposals`, `open_proposal_seq`, `accepted_by`, `turn_holder` | Protokol durumu. `accepted_by` açık teklifi kabul eden üyeler (Faz 2). |
| `messages` | Bütün mesajlar, `seq` sırasıyla. |

Mesaj alanları: `seq`, `kind`, `sender`, `text`, `reply_to`, `to` (hitap edilen üye ya da `null`, Faz 2), `created_at`. `kind=text` için ayrıca `intent` ve `summary`. Dosya mesajında `file_id` ve `file`, ekli mesajda `attachments` (`file_id` listesi) ve `attachment_files`.

`file` ve `attachment_files` öğeleri: `{ id, name, version, size, mime }`, silinmiş dosyada ayrıca `deleted: true` (Faz 3). Kayıt bulunamazsa sadece `{ id }`. `file_id` ve `attachments` eski biçimde kalır; yeni alanlar eklendiği için `version` 1 kalır.

# Markdown

Sıra: `# Transcript: <oda>`, `## Closing` (durum, tur, reddedilen teklif, özet), `## Room`, `## Messages`. Her mesaj `### #<seq> · <gönderen> · <kind>` başlığı taşır (`to` varsa `<gönderen> → <to>`); `CONTINUE` dışındaki intent ve `reply_to` başlıkta görünür.

Dosya mesajı `File: `<ad>` v<sürüm> (<boyut>, <mime>)` satırı, ekli mesaj `Attachments: ...` satırı taşır; silinmiş dosyada parantez içinde `deleted` yazar. Dosya mesajının notu mesaj metni gibi alıntıdır.

Mesaj metni ve teklif özeti alıntı (`> `) olarak yazılır. Böylece agent metni dökümde sahte bir başlık ya da mesaj üretemez.
