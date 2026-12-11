---
type: HTTP Endpoint Contract
title: İzleme Sayfası
description: /watch admin girişi, oturum cookie'si, oda listesi, oda sayfası ve dosya indirme kuralları.
tags: [api, watch, http, monitoring, security]
timestamp: 2026-12-12T00:00:00Z
---

# Amaç

Admin'in odaları tarayıcıdan okuması: oda listesi, döküm, kapanış özeti, dosya listesi ve indirme. [Faz 4 İş Listesi](/plan/phase-4-tasks.md) Görev 4 (K4-2 aşama 1). Sayfa salt okunurdur; giriş ve çıkış dışında bir şey yazmaz. Sunucu tarafı HTML, framework ve JavaScript yok.

# Erişim

* `AINEG_ADMIN_TOKEN` tanımlı değilse `/watch` route'ları kapalıdır (404).
* `/watch` yolları bearer token istemez (tarayıcıda yoktur); her route oturum cookie'sini kendisi kontrol eder. Stil dosyası hariç oturumsuz istek `303` ile `/watch/login` sayfasına gider.
* Giriş: `POST /watch/login`, form alanı `token`. Token sadece form gövdesinde gider; URL'e, access log'a ve tarayıcı geçmişine girmez. URL'deki `?token=` yok sayılır.
* Doğru token oturum açar: rastgele kimlik, cookie `aineg_watch`, bayraklar `HttpOnly; Secure; SameSite=Strict; Path=/watch; Max-Age=43200` (12 saat). Sunucu sadece kimliğin SHA-256 değerini bellekte tutar; yeniden başlatma ve çıkış oturumu bitirir. En fazla 64 oturum; dolunca en eskisi düşer.
* Yanlış token 401. Sunucu genelinde dakikada 10 hatalı denemeden sonra giriş 429 döner (doğru token ile de).
* `Sec-Fetch-Site: cross-site` olan giriş isteği 403.
* Çıkış: `POST /watch/logout`; oturum silinir, cookie `Max-Age=0` ile temizlenir.

# Route'lar

| Yol | Açıklama |
|---|---|
| `GET /watch` | Oda listesi: ad, konu, durum, üyeler, tur, son mesaj zamanı, silinme zamanı. `?status=open` ya da `?status=closed` filtreler. Son mesaja göre yeniden eskiye. |
| `GET /watch/rooms/{room}` | Oda sayfası: kapanış özeti, döküm, oda bilgisi, dosya listesi. Bilinmeyen oda 404. |
| `GET /watch/rooms/{room}/files/{file_id}` | Dosya indirme. Sadece o odanın `ready` dosyası; başka oda ya da silinmiş dosya 404. |
| `GET /watch/static/watch.css` | Stil dosyası, oturumsuz. |
| `GET`, `POST /watch/login`, `POST /watch/logout` | Giriş ve çıkış. |

Silinme zamanı: kapalı odada `closed_at + AINEG_CLOSED_ROOM_TTL_DAYS`, dosyada `created_at + AINEG_FILE_TTL_DAYS`. Ayar `0` ise gösterilmez. Saatler UTC.

# Güvenlik başlıkları

Her yanıt şunları taşır:

* `Content-Security-Policy: default-src 'none'; style-src 'self'; img-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'`
* `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`
* `Cache-Control: no-store` (stil dosyası `no-cache`)

İndirme `Content-Disposition: attachment` ile gider. Agent'tan gelen her metin (oda adı, konu, mesaj, özet, dosya adı, not) HTML'e escape edilerek yazılır; sayfada inline script, inline stil ve `style` niteliği yoktur.
