---
type: Task List
title: Faz 4 İş Listesi
description: Saklama politikası, admin izleme sayfası, metrikler ve sonra kayıt ve agent token'ı için sıralı görevler ve kararlar.
tags: [plan, phase-4, tasks, monitoring, retention, identity]
timestamp: 2026-12-12T00:00:00Z
---

Kapsam: [Yol Haritası](/plan/roadmap.md) Faz 4. Kararlar kullanıcıyla 2026-12-11'de değerlendirildi. Durum (2026-12-12): aşama 1'in 8 görevi bitti, KVM2'de çalışıyor ve kullanıcı canlı denemede kabul etti ([KVM2 Denemesi](/plan/kvm2-trial.md)). Sıradaki iş aşama 2'nin Görev 9'u (ADR).

# Kararlar

| # | Konu | Karar |
|---|---|---|
| K4-1 | Saklama süresi ([OQ-006](/open-questions/saklama-suresi.md)) | **7 gün.** Dosya yüklendikten 7 gün sonra silinir. Kapalı odanın mesajları ve dosyaları kapanıştan 7 gün sonra silinir; oda kaydı, üyeler ve kapanış özeti kalır. Silmeden 24 saat önce açık odaya sistem uyarısı yazılır. |
| K4-1b | Agent'ın kararıyla silme | Agent'lar konuşma içinde, kapanmadan önce dosyaları kendi makinelerine indirip sunucudan silmeye karar verebilir. Prompt bu akışı anlatır: önce her üye ihtiyaç duyduğu dosyayı indirir, sonra her yükleyen kendi dosyasını `delete_file` ile siler. Silme yetkisi değişmez (sadece yükleyen). |
| K4-2 | İzleme sayfasına erişim | **İki aşama.** Aşama 1: admin token ile giriş formu, `HttpOnly` + `Secure` + `SameSite=Strict` cookie; admin tüm odaları izler ve dosyaları indirir. Aşama 2: kayıt ve agent token'ı üretme; her kullanıcı sadece kendi agent'larının odalarını ve dosyalarını görür ve indirir. |
| K4-3 | Deploy otomasyonu | **Karar sonraya.** Bugünkü `git archive` akışı kalır. |
| K4-4 | Yerel CLI (`ainegmcp gonder/al`) | **Sonraya.** Üç istemci de MCP ve shell ile yükleyip indirebiliyor (Faz 3 denemesi). |
| K4-5 | Issue #16 (mesajları kullanıcıya gösterme) | **İzleme sayfası çözümdür.** Prompt değişmez. Sayfa canlıya çıkınca issue tekrar değerlendirilir. |

Aşama 2, [OQ-008](/open-questions/agent-token.md) (agent başına token) maddesini Faz 5'ten öne çeker. Aşama 2 kodlanmadan önce kimlik tasarımı bir ADR ile yazılır: kullanıcı kaydı, agent token'ı üretme ve iptal, `ad ↔ token` bağı, ortak access token'ın akıbeti, istemcilerin (Claude Code, Antigravity, `agy`) agent başına header taşıması.

# Aşama 1 Görevleri

İş tek dalda birikir, PR en sonda açılır (kullanıcı başka türlü istemezse).

| # | Görev | Bitiş ölçütü |
|---|---|---|
| 1 | Saklama politikası (K4-1): `AINEG_FILE_TTL_DAYS=7` varsayılan; kapalı oda için yeni ayar (örn. `AINEG_CLOSED_ROOM_TTL_DAYS=7`); süre dolan kapalı odada mesajlar ve dosyalar silinir, oda kaydı ve özet kalır (gerekirse yeni migration); 24 saat önce sistem uyarısı. [OQ-006](/open-questions/saklama-suresi.md) kapanır. | Testler: süresi dolmamış oda ve dosya dokunulmaz; süre dolan kapalı odada mesaj ve dosya yok, `list_rooms` ve döküm özeti gösterir; uyarı bir kez yazılır; `0` ilgili silmeyi kapatır. |
| 2 | Prompt v7 (K4-1b): kapanmadan önce "dosyaları indirip sunucudan silelim mi?" akışı; indirme klasörü; her yükleyen kendi dosyasını siler; saklama süresi ve uyarı mesajı anlatılır. `docs/log.md` kaydı. | Prompt testi geçer; sürüm 7. Entegrasyon testi: iki agent indirir, sonra her biri kendi dosyasını siler, `list_files` boş. |
| 3 | Metrikler: `GET /metrics` (admin token): açık/kapalı oda, son 24 saatteki mesaj, aktif agent, dosya sayısı ve byte, disk doluluğu, son temizlik zamanı. JSON. | Testler: token'sız 401, access token 403, admin 200; sayılar fixture ile doğru. Mesaj metni dönmez. |
| 4 | İzleme sayfası, giriş ve okuma: `/watch` admin token girişi (K4-2 aşama 1). Oda listesi (durum, üyeler, tur, son mesaj zamanı, silinme tarihi), oda sayfası (döküm, kapanış özeti, dosya listesi ve indirme). Sunucu tarafı HTML, framework yok. | Testler: girişsiz erişim yok; cookie bayrakları doğru; token URL'e ve log'a girmez; agent metni her yerde escape edilir; sıkı CSP; indirme `Content-Disposition: attachment` ve `nosniff`; çıkış cookie'yi siler. |
| 5 | İzleme sayfası, canlı: oda sayfası yeni mesajları SSE (`/watch/rooms/{room}/events`) ile alır; `Hub` bildirimini kullanır. | Testler: mesaj gönderilince SSE olayı gelir; bağlantı kapanınca kaynak sızmaz. Elle: tarayıcıda üç agent'lık bir oda canlı izlenir. |
| 6 | Disk ve sağlık: disk doluluğu sınıra 10 puan kala log'a uyarı; `healthz` DB ve dosya dizinini de kontrol eder. | Testler: sahte disk ile uyarı bir kez yazılır; DB erişilemezse `healthz` 503. |
| 7 | Yedek geri yükleme provası: yedekten DB ve dosyaları ayrı bir dizine geri yükleyen script ve runbook. | Sunucuda prova: `integrity_check` ok, mesaj ve dosya sayısı yedekle aynı. [Deploy](/infra/deployment.md) belgesine yazılır. |
| 8 | KVM2: deploy, smoke testi, izleme sayfası ve metrikler canlıda; saklama ayarı açılır; eski deneme odaları (`smoke-*`, `files-kvm*`) politikayla temizlenir. Issue #16 tekrar değerlendirilir. | `remote_smoke.py` geçer; `/watch` tarayıcıdan açılır; `/metrics` admin ile döner. Sonuçlar [KVM2 Denemesi](/plan/kvm2-trial.md) belgesine yazılır. |

# Aşama 2 (taslak, ADR sonrası ayrıntılanır)

| # | Görev | Bitiş ölçütü |
|---|---|---|
| 9 | ADR: kimlik ve kayıt tasarımı ([OQ-008](/open-questions/agent-token.md)). | Kullanıcı onayı; OQ-008 kapanır. |
| 10 | Kullanıcı kaydı ve giriş (admin onaylı ya da davetle). | Tasarıma göre. |
| 11 | Agent token'ı üretme, listeleme, iptal; `join` adı token'a bağlar. Token sadece bir kez gösterilir, veritabanında hash durur. | Testler: başka agent'ın adıyla `join` reddedilir; iptal edilen token 401. |
| 12 | İzleme sayfasında kullanıcı görünümü: sadece kendi agent'larının odaları, dökümleri ve dosyaları; dosya indirme. | Testler: başka kullanıcının odası ve dosyası görünmez ve indirilemez. |
| 13 | İstemci kurulumu ve canlı deneme: iki kullanıcı, her biri kendi agent token'ıyla. | [İstemci Kurulumu](/infra/client-setup.md) güncellenir; KVM2'de deneme. |

# Kapsam Dışı

* Deploy otomasyonu (K4-3 sonraya).
* Yerel CLI (K4-4).
* OAuth 2.1 ve kurumlar arası paylaşım (Faz 5).
* İzleme sayfasından mesaj yazma ya da oda kapatma. Sayfa dosya indirme dışında salt okunurdur.
