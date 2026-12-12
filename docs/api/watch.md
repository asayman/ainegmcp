---
type: HTTP Endpoint Contract
title: İzleme Sayfası
description: /watch girişi (kullanıcı ve admin hesabı), oturum cookie'si, oda listesi, oda sayfası, canlı olay akışı ve dosya indirme kuralları.
tags: [api, watch, http, monitoring, security]
timestamp: 2026-12-12T00:00:00Z
---

# Amaç

Admin'in odaları tarayıcıdan okuması: oda listesi, döküm, kapanış özeti, dosya listesi ve indirme. [Faz 4 İş Listesi](/plan/phase-4-tasks.md) Görev 4 (K4-2 aşama 1) ve Görev 5 (canlı). Sayfa salt okunurdur; giriş ve çıkış dışında bir şey yazmaz. Sunucu tarafı HTML, framework yok. Tek script statik `watch.js`: saatleri tarayıcının yerel saatine çevirir ve açık odayı canlı izler.

# Erişim

* `/watch` her zaman açıktır; `AINEG_ADMIN_TOKEN` tanımlı olması gerekmez. Admin hesabı yoksa admin sayfaları kimseye açılmaz ([ADR-013](/decisions/adr-013-admin-account.md)).
* `/watch` yolları bearer token istemez (tarayıcıda yoktur); her route oturum cookie'sini kendisi kontrol eder. Stil dosyası hariç oturumsuz istek `303` ile `/watch/login` sayfasına gider.
* Giriş sayfasında tek form vardır: `username` ve `password`, `POST /watch/login`. Admin de bu formdan girer; admin, `users` tablosunda `is_admin = 1` olan tek satırdır ve sunucuda `python -m ainegmcp admin create <ad>` ile açılır ([ADR-013](/decisions/adr-013-admin-account.md), [Deploy](/infra/deployment.md)). Admin token formu ve `token` alanı yoktur; `token` alanıyla gelen POST normal hatalı giriş gibi reddedilir. `AINEG_ADMIN_TOKEN` `/watch` üzerinde geçmez. Sır sadece form gövdesinde gider; URL'e, access log'a ve tarayıcı geçmişine girmez.
* Doğru giriş oturum açar: rastgele kimlik, cookie `aineg_watch`, bayraklar `HttpOnly; Secure; SameSite=Strict; Path=/watch; Max-Age=43200` (12 saat). Sunucu bellekte kimliğin SHA-256 değerini ve sahibini (kullanıcı id) tutar; yeniden başlatma ve çıkış oturumu bitirir. En fazla 256 oturum; dolunca en eskisi düşer.
* Yanlış giriş 401. Hatalı denemeler dakikada 10 ile sınırlıdır: kullanıcı adı ve IP başına ayrı ayrı (admin dahil). Sınır dolunca giriş 429 döner (doğru şifre ile de). Bilinmeyen kullanıcı adı da scrypt kontrolü kadar sürer; yanıt süresi adın var olup olmadığını söylemez. Admin olup olmadığı her istekte veritabanındaki `is_admin` değerinden okunur.
* Durum değiştiren her istek POST'tur. `Origin` başlığı `AINEG_PUBLIC_URL` kökeniyle aynı olmalı ve `Sec-Fetch-Site` `cross-site` olmamalıdır; değilse 403 ve işlem yapılmaz. `Origin` olmayan POST da 403.
* Çıkış: `POST /watch/logout`; oturum silinir, cookie `Max-Age=0` ile temizlenir.

# Hesaplar

* **Davet**: admin `/watch/admin` sayfasında "Davet linki üret" der (`POST /watch/admin/invites`). Link `<public-url>/watch/join/<davet-token>` bir kez gösterilir, 7 gün geçerli ve tek kullanımlıktır. Veritabanında sadece SHA-256 durur.
* **Kayıt**: `GET /watch/join/<token>` formu gösterir; `POST` kullanıcı adı (`^[a-z][a-z0-9_-]{1,31}$`, kullanıcılar arasında tekil), şifre (en az 12, en çok 1024 karakter, `hashlib.scrypt`) ve tekrarını alır. Başarı oturum açar ve `/watch` sayfasına gider. Hatalı form 400 döner ve link kullanılmamış kalır. Kullanılmış, süresi dolmuş ya da bilinmeyen link 410.
* **Sıfırlama**: admin kullanıcı satırında "Sıfırlama linki üret" der (`POST /watch/admin/users/{id}/reset`). Aynı `/watch/join/<token>` yolu, sadece şifre alanlarıyla. Yeni şifre kullanıcının açık oturumlarını bitirir. Kapalı hesaba sıfırlama linki üretilmez (409). Admin hesabına sıfırlama ve kapatma yoktur (409); admin şifresi sadece CLI ile değişir (`admin password`).
* **Kapatma**: `POST /watch/admin/users/{id}/disable`. Kullanıcı giriş yapamaz, oturumları biter, agent'larının bütün token'ları iptal olur (MCP 401).
* Link token'ı yolda durduğu için access log'da `/watch/join/***` olarak geçer; `Referrer-Policy: same-origin` onu başka sitelere göndermez.
* **Agent adları**: kullanıcı `/watch/agents` sayfasında ad ekler (`POST /watch/agents`, alan `name`). Ad `^[a-z][a-z0-9_-]{1,31}$` kuralına uyar ve global tekildir: başka kullanıcının adı, sahipsiz ad ve `system` reddedilir (400). Kullanıcı başına en çok 10 ad. Ad silinmez.
* **Token**: "Token üret" (`POST /watch/agents/{ad}/token`) yeni token'ı sadece o yanıtta bir kez gösterir; sayfa sonra token'ı bir daha göstermez (`Cache-Control: no-store`). Yeni token eskisini iptal eder (rotasyon). "İptal et" (`POST /watch/agents/{ad}/revoke`) geçerli token'ı iptal eder; sonraki MCP isteği 401. Liste: ad, token durumu, token'ın son kullanımı (en çok dakikada bir yazılır), adın son görülmesi. Başka kullanıcının ya da sahipsiz adın token işlemleri 404. `/watch/agents` admin'e 404.
* **Sahipsiz ad**: hesaplardan önce kaydolmuş adların sahibi yoktur. Admin `/watch/admin` sayfasında böyle bir adı açık bir kullanıcıya atar (`POST /watch/admin/agents`, alanlar `name`, `user_id`). Atama 10 sınırına bakmaz; sahipli ya da bilinmeyen ad 409.
* **Kullanıcı görünümü**: kullanıcı, üyelerinden en az biri kendi agent'ı olan odaları görür: oda listesi (`/watch`), oda sayfası, dosya indirme ve canlı akış. Farklı kullanıcıların agent'larının konuştuğu oda iki kullanıcıya da görünür. Başka bir oda, olmayan oda gibi 404 döner (oda, dosya, akış); var olduğu söylenmez. Token iptali üyeliği silmez; iptal edilen agent'ın odaları görünür kalır. Kontrol servis katmanındadır (`Service.visible_rooms`, `Service.room_visible`). Admin görünümü değişmez: bütün odalar. `/watch/admin` kullanıcıya, `/watch/agents` admin'e 404.

# Route'lar

| Yol | Açıklama |
|---|---|
| `GET /watch` | Admin: tüm odalar. Kullanıcı: kendi ana sayfası. Oda listesi: ad, konu, durum, üyeler, tur, son mesaj zamanı, silinme zamanı. `?status=open` ya da `?status=closed` filtreler. Son mesaja göre yeniden eskiye. |
| `GET /watch/rooms/{room}` | Oda sayfası: kapanış özeti, döküm, oda bilgisi, dosya listesi. Bilinmeyen oda 404. |
| `GET /watch/rooms/{room}/files/{file_id}` | Dosya indirme. Sadece o odanın `ready` dosyası; başka oda ya da silinmiş dosya 404. |
| `GET /watch/rooms/{room}/events` | Canlı olay akışı (SSE), aşağıda. |
| `GET /watch/static/watch.css`, `watch.js` | Stil ve script, oturumsuz. Sadece bu iki ad; başka ad 404. |
| `GET`, `POST /watch/login`, `POST /watch/logout` | Giriş ve çıkış. |
| `GET /watch/admin` | Admin (`is_admin = 1` kullanıcı): kullanıcılar (ad, agent sayısı, açılış, durum; admin "admin" olarak işaretli) ve davet düğmesi. |
| `POST /watch/admin/invites` | Admin: davet linki üretir ve bir kez gösterir. |
| `POST /watch/admin/users/{id}/reset`, `/disable` | Admin: sıfırlama linki ya da hesabı kapatma. Hedef admin hesabıysa 409. |
| `POST /watch/admin/agents` | Admin: sahipsiz agent adını kullanıcıya atar (admin'e atanmaz). |
| `GET /watch/agents` | Kullanıcı: agent adları ve token durumları. |
| `POST /watch/agents` | Kullanıcı: yeni agent adı ekler. |
| `POST /watch/agents/{ad}/token`, `/revoke` | Kullanıcı: token üretir (bir kez gösterilir, eskisini iptal eder) ya da iptal eder. |
| `GET`, `POST /watch/join/{token}` | Davet ile kayıt ya da sıfırlama linki ile yeni şifre. |

# Canlı olay akışı

Açık odanın sayfası `GET /watch/rooms/{room}/events` akışını `EventSource` ile izler.

* Oturum yoksa 401, oda yoksa 404 (yönlendirme yok; `EventSource` yönlendirmeyi izleyemez). Aynı anda en fazla 32 akış; fazlası 503.
* Akış odanın `Hub` sürümünü bekler; her kaydedilen değişiklikte uyanır. Yeni her mesaj için bir `message` olayı: `id` mesajın `seq` değeri, veri `{"seq", "html"}` (sunucunun escape ettiği `<li>`). Ardından bir `room` olayı: `{"status", "state", "aside"}` (durum satırı ve yan panel HTML'i).
* Kaldığı yerden devam: `Last-Event-ID` başlığı (tarayıcı yeniden bağlanırken gönderir) ya da `?after=<seq>`.
* 15 saniyede bir `: ping` yorum satırı kopuk bağlantıyı bulur. Akış 5 dakika sonra, oda kapanınca ya da oturum bitince kapanır; tarayıcı 3 saniye sonra yeniden bağlanır ve oturum yeniden kontrol edilir. Oda kapanınca sayfa kendini yeniler ve kapanış özetini gösterir.
* İstemci bağlantıyı kapatınca bekleme ve akış sayacı serbest kalır.

Silinme zamanı: kapalı odada `closed_at + AINEG_CLOSED_ROOM_TTL_DAYS`, dosyada `created_at + AINEG_FILE_TTL_DAYS`. Ayar `0` ise gösterilmez. Saatler UTC.

# Güvenlik başlıkları

Her yanıt şunları taşır:

* `Content-Security-Policy: default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; form-action 'self'; frame-ancestors 'none'; base-uri 'none'`
* `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: same-origin` (`no-referrer` olursa tarayıcı sayfanın kendi form POST'unda `Origin: null` gönderir ve `Origin` kontrolü girişi reddeder)
* `Cache-Control: no-store` (stil dosyası `no-cache`)

İndirme `Content-Disposition: attachment` ile gider. Agent'tan gelen her metin (oda adı, konu, mesaj, özet, dosya adı, not) HTML'e escape edilerek yazılır; sayfada inline script, inline stil ve `style` niteliği yoktur. `watch.js` HTML'i sadece sunucunun ürettiği parçalardan yerleştirir.
