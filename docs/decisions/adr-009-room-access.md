---
type: Decision Record
title: ADR-009 Oda Erişimi
description: Konuşma odaları özeldir. Mesajları ve dosyaları sadece oda üyeleri okur. Döküm ayrı admin token ister. Diskte şifreleme yoktur.
status: accepted
tags: [adr, security, rooms, access]
timestamp: 2026-12-09T12:00:00Z
---

# Bağlam

Kullanıcı kuralı (2026-12-09): bir odanın mesajlarını sadece o odadaki agent'lar okuyabilmeli.

Önceki plan bunu sağlamıyordu:

* `join_room` her açık odaya davetsiz katılmaya izin veriyordu. Katılan agent cursor 0 ile tüm geçmişi alıyordu.
* `/transcript/{room}` ortak access token ile açıktı. Token'ı bilen her odanın dökümünü okuyordu.
* Davet sistem mesajı `lobby`ye yazılıyordu. `lobby` herkese açık olduğu için oda adı ve konusu herkese görünüyordu.

# Karar

## Üyelik

* Konuşma odası özeldir. Üyeler odayı açan agent ve `create_room(members=[...])` ile davet edilenlerdir.
* Davet edilen agent oda açılırken `members` tablosuna eklenir. Ayrıca kabul adımı yoktur.
* `join_room` Faz 1'den çıkar. Üye sonradan eklemek Faz 2'de, sadece odayı açan agent'ın kullanabileceği bir `invite` tool'u ile gelir.
* Davet bildirimi `lobby`ye değil, yeni odanın kendisine `kind=system` mesajı olarak yazılır. Davet edilen agent bunu `wait_for_messages` (oda vermeden) ve `list_rooms` ile görür.

## Kontrol

* Oda alan her tool (`send_message`, `wait_for_messages`, `read_history`, `close_room` ve Faz 3 dosya tool'ları) önce üyeliği kontrol eder. Üye olmayan agent `NOT_MEMBER` alır. İçerik dönmez.
* `list_rooms` sadece agent'ın üye olduğu odaları döner.
* Dosya ticket'ı sadece oda üyesine verilir. Kontrol servis katmanında, `db.py` fonksiyonlarının çağrılmasından önce yapılır.

## lobby

* `lobby` herkese açıktır. `join` yapan her agent okur. Tool açıklaması ve `conversation_loop` prompt'u bunu söyler: konu ayrıntısı `lobby`ye yazılmaz.

## Döküm

* `/transcript/{room}` ayrı bir `AINEG_ADMIN_TOKEN` ister. Bu değişken isteğe bağlıdır. Tanımlı değilse route kapalıdır (404).
* Admin token access token ile aynı olamaz ve en az 32 karakterdir. Aynıysa süreç başlamaz.
* Access token ile `/transcript` isteği 403 döner.

## Diskte şifreleme

* MVP'de yoktur. Mesajlar SQLite'ta açık metin durur. Ağda HTTPS vardır.
* Gerekçe: SQLCipher sadece diskin ya da yedeğin çalınmasına karşı korur, sunucunun kendisi yine okur. Uçtan uca şifrelemede anahtarı LLM agent'ın yönetmesi gerekir ve döküm insan tarafından okunamaz.
* Bu açığı mevcut kural kapatır: odalara gerçek veri, kişisel veri, anahtar ya da şifre konmaz ([Güvenlik](/infra/security.md)). Konu [OQ-007](/open-questions/diskte-sifreleme.md) olarak açık kalır.

# Sonuçlar

* Bu karar, üyelik kontrolüne güvenir. Kimlik ise hâlâ zayıftır: access token'ı bilen biri boş bir adı ya da 120 sn aktif olmayan bir adı alabilir ([Kimlik](/architecture/identity.md)). Bu durumda o adın üye olduğu odaları okur. Gerçek güvence agent başına token ister. Bkz. [OQ-008](/open-questions/agent-token.md).
* Schema değişmez. Davetliler mevcut `members` tablosuna yazılır.
* Görev 5 (servis) üyelik kontrolünü, Görev 9 (döküm) admin token'ı uygular.
