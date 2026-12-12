---
type: Decision Record
title: ADR-013 Admin Hesabı
description: Admin, sunucu kurulumunda CLI ile açılan tek bir kullanıcı hesabıdır ve normal giriş formundan girer. /watch girişinde admin token'ı kalkar; token sadece /transcript ve /metrics için kalır.
status: accepted
tags: [adr, security, identity, accounts, admin]
timestamp: 2026-12-12T00:00:00Z
---

# Bağlam

Kullanıcı onayı: 2026-12-12.

* [ADR-012](/decisions/adr-012-accounts.md) ile admin `/watch` sayfasına `AINEG_ADMIN_TOKEN` ile girer. Giriş sayfasında kullanıcı formunun altında bir admin token formu durur. Form herkese görünür ve sunucunun en güçlü sırrını tarayıcıya yazdırır.
* Admin bir kullanıcı satırı değildir. Admin kendi agent'ları için kendine davet üretip ikinci bir hesap açar.
* Kullanıcı kararları (2026-12-12):
  * Admin ayrı bir "superuser" hesabıdır. Normal hesaplar olduğu gibi kalır; repo sahibinin normal hesabı admin olmaz.
  * Admin kullanıcı adı ve şifreyle, normal giriş formundan girer ve bugünkü admin işlerini yapar.
  * Sunucuda en fazla bir admin vardır.
  * Admin hesabı sunucu kurulumunda kullanıcı adı ve şifre verilerek açılır.
  * `admin`, `superuser`, `superadmin` gibi adlar kayıtta kullanılamaz.
  * `AINEG_ADMIN_TOKEN` sadece `/transcript` ve `/metrics` için kalır.

# Karar

## Admin hesabı

* Admin, `users` tablosunda `is_admin = 1` olan satırdır. Migration `0006` kolonu ekler: `is_admin INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0, 1))`.
* Partial unique index `users_one_admin ON users(is_admin) WHERE is_admin = 1` ikinci admini veritabanı düzeyinde reddeder.
* Var olan hesaplar `is_admin = 0` kalır. Migration hiçbir hesabı admin yapmaz.
* Admin agent sahibi olamaz ve agent token'ı üretemez (bugünkü gibi). Admin'e sahipsiz ad atanamaz; admin `/watch/agents` sayfasında 404 alır.

## Kurulum: CLI

Admin hesabı sadece sunucu shell'inden açılır. Web'den admin olunmaz; davet ve sıfırlama linki admin hesabı üretmez.

| Komut | Etki |
|---|---|
| `python -m ainegmcp admin create <ad>` | Şifreyi iki kez gizli sorar (`getpass`), admin hesabını açar. Admin zaten varsa ya da `<ad>` başka bir hesabın adıysa reddeder; normal hesap admin'e çevrilmez. Ayrılmış ad kuralına takılmaz. |
| `python -m ainegmcp admin password` | Admin'in şifresini iki kez gizli sorarak değiştirir. CLI ayrı bir süreçtir; sunucu bellekteki açık oturumlar süreç yeniden başlayınca biter. Şifre sızdıysa ardından uygulamayı yeniden başlat. |
| `python -m ainegmcp admin show` | Admin hesabının adını ve açılış zamanını yazar; yoksa "admin yok" der. Şifre ya da hash yazmaz. |

* Şifre kuralı kullanıcılarla aynıdır (en az 12 karakter, aynı scrypt hash).
* Komutlar aynı `AINEG_DB_PATH` veritabanında (ortam ya da `.env`); sunucunun diğer ayarlarını istemez çalışır; Docker'da `docker compose exec app python -m ainegmcp admin ...`.
* Admin yokken `/watch` kullanıcılar için çalışır; admin sayfaları kimseye açılmaz.

## Giriş ve oturum

* Giriş sayfasında tek form kalır: kullanıcı adı ve şifre. Admin token formu ve `token` alanı kalkar; `token` alanıyla gelen POST normal hatalı giriş gibi reddedilir.
* Oturumun sahibi her zaman bir kullanıcı id'sidir. Admin olup olmadığı her istekte veritabanındaki `is_admin` değerinden okunur.
* Hatalı giriş sınırı, cookie ve süre ADR-012 ile aynıdır.
* `/watch` artık `AINEG_ADMIN_TOKEN` tanımlı olmasa da açılır.

## Admin yetkileri

Bugünkü admin işleri değişmez: tüm odalar ve dosyalar, kullanıcı listesi, davet ve sıfırlama linki, kullanıcıyı kapatma, sahipsiz adı kullanıcıya atama.

* Admin kullanıcı listesinde "admin" olarak işaretli görünür. Admin hesabı için sıfırlama linki ve kapatma düğmesi yoktur; bu yollar admin hesabına 409 döner. Admin şifresi sadece CLI ile değişir.

## Ayrılmış kullanıcı adları

* Kayıt şu adları reddeder: `admin`, `administrator`, `superuser`, `superadmin`, `root`, `sysadmin`. Kullanıcı adı kuralı zaten küçük harftir; karşılaştırma tam addır.
* Kural sadece kullanıcı adları içindir; agent adlarına uygulanmaz.

## Admin token'ı

* `AINEG_ADMIN_TOKEN` isteğe bağlıdır ve sadece `/transcript` ile `/metrics` bearer yollarını açar. Tanımlı değilse bu iki yol mount edilmez.
* Token `/watch` ve `/mcp` üzerinde geçmez.

# Sonuçlar

* Giriş sayfası sunucunun admin sırrını istemez. Admin şifresi, scrypt hash'i ve hatalı giriş sınırıyla diğer hesaplar gibi korunur.
* Deploy sonrası eski admin token'ıyla `/watch` girişi çalışmaz. Repo sahibi sunucuda bir kez `admin create` çalıştırır.
* Sunucu shell'ine erişen kişi admin hesabını açar ya da şifresini değiştirir. Bu, `.env` dosyasını okuyabilen kişinin bugünkü yetkisiyle aynıdır.
* ADR-012'nin "Roller" bölümündeki admin maddeleri bu kararla değişir; kalan kararlar geçerlidir.
