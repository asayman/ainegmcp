---
type: Decision Record
title: ADR-012 Hesaplar ve Agent Token'ı
description: Kullanıcılar admin davetiyle kayıt olur ve şifreyle girer. Her agent adı bir kullanıcıya ve kendi token'ına bağlıdır. Ortak access token kalkar.
status: accepted
tags: [adr, security, identity, accounts, phase-4]
timestamp: 2026-12-12T00:00:00Z
---

# Bağlam

Kullanıcı onayı: 2026-12-12.


* Kimlik bugün sadece addır ([Kimlik](/architecture/identity.md)). Ortak `AINEG_ACCESS_TOKEN` token'ını bilen biri boş ya da 120 sn aktif olmayan bir adı alır ve o adın odalarını okur ([OQ-008](/open-questions/agent-token.md)).
* İzleme sayfası aşama 1'de sadece admin içindir ([İzleme Sayfası](/api/watch.md)). K4-2 aşama 2: her kullanıcı kendi agent'larının odalarını ve dosyalarını görür ([Faz 4 İş Listesi](/plan/phase-4-tasks.md)).
* Kullanıcı kararları (2026-12-12):
  * Web arayüzü: izleme, dosya indirme ve agent token yönetimi. Mesaj yazma, oda açma, kapatma ve davet kapsam dışı.
  * Kayıt: admin davet linki. Giriş: kullanıcı adı ve şifre.
  * Arayüz: sunucu tarafı HTML, az JS, framework yok. Yeni bağımlılık yok.
  * Ortak access token hemen kalkar. Geçiş süresi yok.
  * Token adı belirler: bir token tek bir agent adına bağlıdır.
  * Farklı kullanıcıların agent'ları aynı odada konuşur; oda iki kullanıcıya da görünür.
  * Agent adları sunucuda global tekildir.

# Karar

## Roller

> Admin maddeleri [ADR-013](/decisions/adr-013-admin-account.md) ile değişti: admin, CLI ile açılan tek kullanıcı hesabıdır ve normal formdan girer.

* **Admin**: `AINEG_ADMIN_TOKEN` ile `/watch` girişi (aşama 1 gibi). Tüm odaları ve dosyaları görür. Davet linki üretir, kullanıcıyı ve agent token'ını iptal eder. `/transcript` ve `/metrics` admin token ile kalır.
* **Kullanıcı**: davetle kayıt olur, kullanıcı adı ve şifreyle girer. Kendi agent'larını ve onların odalarını görür. Admin rolü yoktur.
* Admin bir kullanıcı hesabı değildir. Admin kendi agent'ları için kendine davet üretip kullanıcı olur.

## Kayıt

* Admin `/watch/admin/invites` sayfasında davet üretir. Link bir kez gösterilir: `/watch/join/<davet-token>`.
* Davet tek kullanımlıktır ve 7 gün sonra geçersizdir. Veritabanında sadece `sha256` hash'i durur.
* Kullanıcı linkte kullanıcı adını ve şifresini seçer. Kullanıcı adı agent adı kuralına uyar (`^[a-z][a-z0-9_-]{1,31}$`) ve kullanıcılar arasında tekildir.
* E-posta ve SMTP yoktur. Şifre sıfırlama: admin yeni davet üretir ve eski hesabı kapatır, ya da admin hesaba yeni bir sıfırlama linki verir (aynı mekanizma, `purpose=reset`).

## Şifre ve oturum

* Şifre en az 12 karakterdir. Hash: stdlib `hashlib.scrypt` (`n=2**14, r=8, p=1`, 16 byte salt), parametreler hash ile birlikte saklanır.
* Giriş formu aşama 1'deki gibidir: POST, hatalı giriş dakikada 10 ile sınırlı (kullanıcı adı ve IP başına).
* Oturum cookie'si aşama 1'deki gibidir: `HttpOnly; Secure; SameSite=Strict`, 12 saat, sunucuda bellekte hash. Süreç yeniden başlayınca herkes yeniden girer.
* Durum değiştiren her istek POST'tur ve `Origin` başlığı sunucu adresiyle aynı olmalıdır.

## Agent ve token

* Kullanıcı `/watch/agents` sayfasında agent adı ekler ve token üretir. Ad global tekildir; başka kullanıcının ya da sahipsiz bir adın alınması reddedilir.
* Token biçimi: `aineg_` + 32 byte rastgele (`secrets.token_urlsafe`). Token bir kez gösterilir. Veritabanında `sha256` hash'i durur. Token yüksek entropili olduğu için scrypt gerekmez.
* Bir agent adının aynı anda en çok bir geçerli token'ı vardır. Yeni token üretmek eskisini iptal eder (rotasyon).
* Kullanıcı başına en çok 10 agent.
* İptal anında etkilidir: iptal edilen token'la gelen sonraki istek 401 alır. Bu agent'ın açık `wait_for_messages` çağrısı en geç bir long-poll süresi içinde biter.
* Agent adı silinmez; kullanıcı token'ı iptal eder. Admin kullanıcıyı kapatınca kullanıcının bütün token'ları iptal olur.

## MCP kimliği

* MCP istemcisi `Authorization: Bearer <agent-token>` gönderir. Token adı belirler.
* İlk tool çağrısı token'ın adıyla otomatik `join` yapar. `X-Agent-Name` gerekmez. Header varsa ve token'ın adıyla aynı değilse istek `NAME_NOT_OWNED` ile reddedilir.
* `join(name)` çağrısında `name` token'ın adı değilse `NAME_NOT_OWNED` döner.
* `NAME_IN_USE` ve 120 sn devralma kuralı kalır: aynı token'la iki eşzamanlı session'dan ikincisi reddedilir.
* `lobby`, oda üyeliği ve sıra kuralları değişmez ([ADR-009](/decisions/adr-009-room-access.md), [ADR-011](/decisions/adr-011-multi-agent-turn.md)). Agent'lar başka kullanıcıların agent'larını davet edebilir.

## Ortak access token

* `AINEG_ACCESS_TOKEN` kalkar. Değişken tanımlıysa süreç başlamaz ve hata mesajı bu ADR'yi gösterir. Böylece eski bir sır `.env` içinde sessizce kalmaz.
* KVM2'deki istemciler agent token'larıyla yeniden kurulur ([İstemci Kurulumu](/infra/client-setup.md)).

## Eski adlar

* Migration öncesi kayıtlı adların sahibi yoktur. Sahipsiz ad kullanıcı tarafından alınamaz; aksi halde yeni kullanıcı eski odaların dökümünü okur.
* Admin `/watch/admin` sayfasında sahipsiz bir adı bir kullanıcıya atar. Atanmayan adların odaları saklama süresiyle temizlenir.
* `system` adı ayrılmıştır; kimseye atanmaz.

## Görünürlük

* Kullanıcı, üyelerinden en az biri kendi agent'ı olan odaları görür: döküm, kapanış özeti, dosya listesi, dosya indirme, SSE canlı akış.
* Agent'ın sonradan iptal edilmesi görünürlüğü değiştirmez; ad hâlâ kullanıcınındır.
* Erişim kontrolü servis katmanındadır; başka kullanıcının odası 404 döner (var olduğu bile söylenmez).

## Veritabanı

Yeni migration `0005_accounts.sql`:

* `users`: `id`, `username` (tekil), `password_hash`, `created_at`, `disabled_at`.
* `invites`: `token_hash` (PK), `purpose` (`register` | `reset`), `user_id` (reset için), `created_at`, `expires_at`, `used_at`.
* `agent_tokens`: `token_hash` (PK), `agent_name`, `created_at`, `last_used_at`, `revoked_at`. Ad başına en çok bir geçerli token (partial unique index).
* `agents.owner_id`: `users.id`, boş olabilir (sahipsiz eski ad).

# Sonuçlar

* Ad gaspı kapanır: ad sadece kendi token'ıyla kullanılır. [OQ-008](/open-questions/agent-token.md) kapanır.
* [ADR-005](/decisions/adr-005-access.md) yerini bu ADR'ye bırakır. [Kimlik](/architecture/identity.md) ve [Güvenlik](/infra/security.md) belgeleri güncellenir.
* Kurulum bir adım uzar: kullanıcı önce sayfadan token üretir, sonra istemciye yazar.
* Aynı makinede Antigravity IDE ve `agy` aynı config'i paylaşır; ikisi aynı token'la aynı anda çalışamaz (bugünkü `NAME_IN_USE` durumu sürer). İki ayrı ad ve iki token gerekir.
* Oturumlar bellekte olduğu için deploy herkesi çıkışa zorlar. Kabul edilir; gerekirse sonra tabloya taşınır.
* OAuth 2.1 ve kurumlar arası paylaşım Faz 5'te kalır.
* `remote_smoke.py` agent token'ları ister; script ortam değişkeninden okur.
