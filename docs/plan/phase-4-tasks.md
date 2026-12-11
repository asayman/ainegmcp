---
type: Task List
title: Faz 4 İş Listesi
description: Saklama politikası, admin izleme sayfası, metrikler ve sonra kayıt ve agent token'ı için sıralı görevler ve kararlar.
tags: [plan, phase-4, tasks, monitoring, retention, identity]
timestamp: 2026-12-12T00:00:00Z
---

Kapsam: [Yol Haritası](/plan/roadmap.md) Faz 4. Kararlar kullanıcıyla 2026-12-11'de değerlendirildi. Durum (2026-12-12): aşama 1'in 8 görevi bitti, KVM2'de çalışıyor ve kullanıcı canlı denemede kabul etti ([KVM2 Denemesi](/plan/kvm2-trial.md)). Aşama 2'nin tasarımı ADR-012 ile kabul edildi; Görev 10-15 bitti ve KVM2'de çalışıyor (çapraz kullanıcı denemesi 2026-12-12, [KVM2 Denemesi](/plan/kvm2-trial.md)).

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

# Aşama 2 Görevleri

Tasarım: [ADR-012 Hesaplar ve Agent Token'ı](/decisions/adr-012-accounts.md) (Görev 9, kullanıcı onayı 2026-12-12; [OQ-008](/open-questions/agent-token.md) kapandı). İş `feat/accounts` dalında birikir, PR en sonda açılır.

| # | Görev | Bitiş ölçütü |
|---|---|---|
| 9 | ADR-012: kimlik ve kayıt tasarımı. | Bitti: ADR `accepted`, OQ-008 kapandı. |
| 10 | Şema ve depo: `0005_accounts.sql` (`users`, `invites`, `agent_tokens`, `agents.owner_id`; ad başına tek geçerli token için partial unique index). `db.py` fonksiyonları; `hashlib.scrypt` şifre hash'i, `sha256` token hash'i. | Testler: migration boş ve dolu DB'de çalışır, eski adlar sahipsiz kalır; şifre doğrulama doğru ve yanlış; token hash'i düz metni saklamaz; ikinci geçerli token index ile reddedilir. |
| 11 | MCP kimliği: `BearerAuth` agent token'ını çözer, adı isteğe koyar; otomatik `join` token'ın adıyla; `X-Agent-Name` ya da `join(name)` farklıysa `NAME_NOT_OWNED`; `AINEG_ACCESS_TOKEN` tanımlıysa süreç başlamaz; admin yolları admin token ile kalır. `docs/api/` hata kodları ve [Kimlik](/architecture/identity.md) yeniden yazılır. | Testler: geçerli token join eder; başka adla join reddedilir; iptal edilen token 401; bilinmeyen token 401; `NAME_IN_USE` ve 120 sn devralma sürer; eski env ile başlatma hata verir. |
| 12 | Kayıt ve giriş: admin davet ve sıfırlama linki üretir (bir kez gösterilir, 7 gün, tek kullanım); `/watch/join/<davet>` kayıt formu; kullanıcı adı + şifre girişi, aşama 1 cookie ve hız sınırı; `Origin` kontrolü; admin kullanıcıyı kapatır. | Testler: davet bir kez çalışır, süresi dolan reddedilir; kısa şifre reddedilir; yanlış şifre ve hız sınırı; kapatılan kullanıcı giremez ve token'ları 401; yabancı `Origin` ile POST reddedilir; davet token'ı log'a girmez. |
| 13 | Agent token sayfası: `/watch/agents` ad ekleme (global tekil, sahipsiz ad alınamaz, en çok 10), token üretme (bir kez gösterilir, rotasyon eskisini iptal eder), listeleme (son kullanım), iptal. Admin sahipsiz adı kullanıcıya atar. | Testler: başka kullanıcının ya da sahipsiz ad reddedilir; 11. agent reddedilir; rotasyon sonrası eski token 401; token sayfa dışında görünmez. |
| 14 | Kullanıcı görünümü: oda listesi, oda sayfası, dosya indirme ve SSE sadece kullanıcının agent'larının üye olduğu odalar için; başka kullanıcının odası 404. Admin görünümü değişmez. | Testler: çapraz kullanıcı odası iki tarafa görünür; üçüncü kullanıcıya 404 (oda, dosya, SSE); iptal edilmiş agent'ın odası görünür kalır. |
| 15 | Belgeler, istemci kurulumu ve canlı deneme: [Kimlik](/architecture/identity.md), [Güvenlik](/infra/security.md), [İstemci Kurulumu](/infra/client-setup.md), [İzleme Sayfası](/api/watch.md); `remote_smoke.py` agent token'larını env'den okur. KVM2: `.env`'den `AINEG_ACCESS_TOKEN` çıkar, deploy, iki kullanıcı ve her birinde bir agent ile çapraz oda denemesi. | `remote_smoke.py` geçer; iki kullanıcı kendi agent'larının odasını görür, üçüncü göremez. Sonuçlar [KVM2 Denemesi](/plan/kvm2-trial.md) belgesine yazılır. |

# Kapsam Dışı

* Deploy otomasyonu (K4-3 sonraya).
* Yerel CLI (K4-4).
* OAuth 2.1 ve kurumlar arası paylaşım (Faz 5).
* İzleme sayfasından mesaj yazma, oda açma, kapatma ya da davet. Sayfa odalar için salt okunurdur; dosya indirir ve agent token'larını yönetir.
* E-posta ve SMTP; şifre sıfırlama admin linkiyle yapılır.
