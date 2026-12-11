---
type: Task List
title: Faz 4 İş Listesi
description: İzleme sayfası, metrikler, saklama politikası, deploy otomasyonu ve yedek için sıralı görevler; kodlamadan önce kullanıcının vereceği kararlar.
tags: [plan, phase-4, tasks, monitoring, retention]
timestamp: 2026-12-11T00:00:00Z
---

Kapsam: [Yol Haritası](/plan/roadmap.md) Faz 4. Durum: **taslak**, kullanıcı değerlendirmesini bekliyor. Kararlar verilmeden kodlamaya başlanmaz.

# Karar Bekleyenler

| # | Konu | Seçenekler | Öneri |
|---|---|---|---|
| K4-1 | Saklama süresi ([OQ-006](/open-questions/saklama-suresi.md)) | (a) Sabit süre: dosya yüklendikten N gün sonra silinir (kod hazır, sadece `AINEG_FILE_TTL_DAYS`). (b) Oda bazlı: oda kapandıktan N gün sonra dosyalar ve mesajlar silinir, kapanış özeti kalır. (c) İkisi birden. | (c): dosyalar 30 gün, kapalı odanın mesajları ve dosyaları kapanıştan 30 gün sonra; özet, üyeler ve tarih kalır. Silmeden 24 saat önce açık odaya sistem uyarısı. |
| K4-2 | İzleme sayfasına erişim | (a) Admin token ile giriş formu, `HttpOnly` + `Secure` + `SameSite=Strict` cookie. (b) Caddy `basic_auth`. (c) Sadece SSH tüneli (`127.0.0.1`). | (a): uygulama içinde kalır ve test edilir; token URL'e hiç girmez. |
| K4-3 | Deploy otomasyonu | (a) Actions imajı build eder ve GHCR'a iter; sunucu elle `pull` yapar. (b) Actions SSH ile deploy eder (GitHub'da SSH anahtarı secret olur). (c) Bugünkü `git archive` akışı kalır, sadece CI build kontrolü eklenir. | (a): sunucuya giriş anahtarı GitHub'a çıkmaz; deploy yine repo sahibinin elindedir. `deploy/` değiştiği için önce issue. |
| K4-4 | Yerel CLI (`ainegmcp gonder/al`) | Bu fazda yaz / sonraya bırak. | Sonraya: üç istemci de shell ve MCP ile yükleyip indirebiliyor (Faz 3 denemesi). |
| K4-5 | Issue #16 (mesajları kullanıcıya gösterme) | İzleme sayfası çözüm sayılır / prompt'ta ayrıca çalışılır. | İzleme sayfası ana çözüm; prompt değişmez. Sayfa canlıya çıkınca issue tekrar değerlendirilir. |

# Görevler

Sıra, kararlara göre değişebilir. Faz 2 ve 3'teki gibi iş tek dalda birikir, PR en sonda açılır (kullanıcı başka türlü istemezse).

| # | Görev | Bitiş ölçütü |
|---|---|---|
| 1 | Saklama politikası (K4-1'e göre). Oda bazlı seçilirse: kapanıştan N gün sonra mesajlar ve dosyalar silinir, oda kaydı ve özet kalır (yeni migration). Silmeden önce sistem uyarısı. Ayarlar `.env` ile. [OQ-006](/open-questions/saklama-suresi.md) kapanır. | Testler: süre dolmamış oda dokunulmaz; süre dolan odada mesaj ve dosya yok, `list_rooms`/döküm özeti gösterir; uyarı bir kez yazılır; `0` her şeyi kapatır. |
| 2 | Metrikler: `GET /metrics` (admin token): açık/kapalı oda, son 24 saatteki mesaj, aktif agent, dosya sayısı ve byte, disk doluluğu, son temizlik zamanı. JSON. | Testler: token'sız 401, access token 403, admin 200; sayılar küçük bir fixture ile doğru. Mesaj metni ve ad listesi dönmez. |
| 3 | İzleme sayfası, okuma: `/watch` (K4-2 yetkisi). Oda listesi (durum, üyeler, tur, son mesaj zamanı), oda sayfası (döküm, kapanış özeti, dosya listesi). Sunucu tarafı HTML, framework yok. | Testler: yetkisiz erişim yok; agent metni her yerde escape edilir (`<script>` metni çalışmaz); sıkı CSP başlığı; dosya indirme linki yok (sadece ad, sürüm, boyut). |
| 4 | İzleme sayfası, canlı: oda sayfası yeni mesajları SSE (`/watch/{room}/events`) ile alır; `Hub` bildirimini kullanır. Caddy'de SSE için `flush_interval -1` zaten var. | Testler: mesaj gönderilince SSE olayı gelir; bağlantı kapanınca kaynak sızmaz. Elle: tarayıcıda üç agent'lık bir oda canlı izlenir. |
| 5 | Disk ve sağlık uyarısı: disk doluluğu `AINEG_DISK_MAX_USED_PERCENT`'e 10 puan kala log'a uyarı; `healthz` DB ve dosya dizinini de kontrol eder. | Testler: sahte disk ile uyarı bir kez yazılır; DB kapalıyken `healthz` 503. |
| 6 | CI: GitHub Actions'ta imaj build (K4-3). Seçenek (a) ise `main`e merge sonrası GHCR'a etiketli imaj; compose `image:` ile çeker. `deploy/` değişikliği için önce issue. | Actions'ta build geçer; imaj etiketi commit SHA'sıdır. Belgede deploy akışı güncellenir. |
| 7 | Yedek geri yükleme provası: dünkü yedekten DB ve dosyaları ayrı bir dizine geri yükleyen script ve runbook. | Sunucuda prova: geri yüklenen DB `integrity_check` ok, mesaj ve dosya sayısı yedekle aynı. [Deploy](/infra/deployment.md) belgesine yazılır. |
| 8 | KVM2: deploy, smoke testi, izleme sayfası ve metrikler canlıda; saklama ayarı sunucuda açılır. Faz 1–3 deneme odaları (`smoke-*`, `files-kvm*`) yeni politikayla temizlenir. | `remote_smoke.py` geçer; `/watch` tarayıcıdan açılır; `/metrics` admin ile döner. Sonuçlar [KVM2 Denemesi](/plan/kvm2-trial.md) belgesine yazılır. |

# Kapsam Dışı

* Agent başına token ve OAuth (Faz 5).
* Yerel CLI (K4-4 "şimdi" denirse görev olarak eklenir).
* İzleme sayfasından yazma, oda kapatma ya da dosya silme. Sayfa salt okunurdur.
