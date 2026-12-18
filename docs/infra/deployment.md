---
type: Runbook
title: Deploy
description: Sunucuda Caddy (systemd) ve Docker Compose ile ainegmcp servisinin kurulumu ve güncellenmesi.
tags: [infra, deploy, docker, caddy]
timestamp: 2026-12-12T00:00:00Z
---

# Servisler

| Servis | Nasıl çalışır | Port | Veri |
|---|---|---|---|
| `caddy` | Sunucuda apt + systemd. Tüm sitelerin ortak ön kapısı. Bkz. [ADR-008](/decisions/adr-008-reverse-proxy.md). | 80, 443 (dış) | `/etc/caddy/Caddyfile` |
| `app` | Docker Compose, `ghcr.io/<owner>/ainegmcp` ya da yerel build | `127.0.0.1:8000` (sadece loopback) | `./data:/data` |

Uygulama portu `ports: ["127.0.0.1:8000:8000"]` ile açılır. `0.0.0.0` üzerinde açılan bir Docker portu `ufw` kurallarını atlar ve internete açılır. Bu yüzden loopback dışında port açılmaz.

# Caddyfile (taslak)

Repo'daki kaynak `deploy/Caddyfile` dosyasıdır. Sunucudaki `/etc/caddy/Caddyfile` bu bloğu ve sunucudaki diğer sitelerin bloklarını içerir.

```
mcp.<ip-tireli>.sslip.io {
  @upload path /files/up/*
  handle @upload {
    request_body { max_size 51MB }
    reverse_proxy 127.0.0.1:8000 {
      transport http { read_timeout 15m write_timeout 15m }
    }
  }
  handle {
    request_body { max_size 512KB }
    reverse_proxy 127.0.0.1:8000 {
      transport http { read_timeout 120s }
      flush_interval -1
    }
  }
}
```

* `flush_interval -1`: SSE akışı tamponlanmadan geçer.
* Genel body limiti 512 KB: inline metin dosyası (256 KB) ve JSON-RPC zarfı sığar. Büyük dosya sadece `/files/up/*` üzerinden gelir.

# Ortam Değişkenleri (.env)

| Değişken | Varsayılan | Açıklama |
|---|---|---|
| `AINEG_ACCESS_TOKEN` | (kaldırıldı) | Artık yok. Tanımlıysa (boş bile olsa) süreç başlamaz (çıkış kodu 2). Agent'lar kendi token'ını kullanır ([ADR-012](/decisions/adr-012-accounts.md)). |
| `AINEG_ADMIN_TOKEN` | (yok) | İsteğe bağlı. Sadece `/transcript` ve `/metrics` için ayrı token; `/watch` girişini açmaz. Tanımlı değilse bu iki route kapalı. En az 32 karakter; kısaysa süreç başlamaz. Boş değer tanımsız sayılır. Bkz. [ADR-009](/decisions/adr-009-room-access.md). |
| `AINEG_PUBLIC_URL` | (zorunlu) | Ticket URL'lerinin tabanı, örn. `https://mcp.<ip-tireli>.sslip.io`. |
| `AINEG_HOST` | `127.0.0.1` | Dinlenen adres. Docker imajında `0.0.0.0`; dışarıya sadece compose'taki `127.0.0.1:8000` açılır. |
| `AINEG_PORT` | `8000` | |
| `AINEG_FORWARDED_ALLOW_IPS` | `127.0.0.1` | `X-Forwarded-For` ve `X-Forwarded-Proto` header'larına güvenilen proxy adresleri (IP ya da CIDR, virgülle). Docker'da Caddy uygulamaya bridge gateway adresinden bağlanır; `deploy/compose.yaml` bu yüzden `127.0.0.1,172.16.0.0/12` verir. Yanlışsa giriş hız sınırı ve access log tüm istemcileri tek IP olarak görür. `*` kabul edilmez. |
| `AINEG_DB_PATH` | `/data/ainegmcp.db` | |
| `AINEG_FILES_DIR` | `/data/files` | |
| `AINEG_DEFAULT_MAX_TURNS` | `50` | |
| `AINEG_RATE_PER_MIN` | `20` | Mesaj hız limiti. |
| `AINEG_WAIT_MAX_S` | `60` | Long-poll üst sınırı. |
| `AINEG_TURN_TIMEOUT_S` | `600` | Sıra süresi. Bkz. [Konuşma Protokolü](/architecture/conversation-protocol.md). |
| `AINEG_IDLE_TIMEOUT_S` | `1800` | Agent mesajı olmayan oda bu süreden sonra kapanır. |
| `AINEG_MAX_REJECTED_PROPOSALS` | `3` | Bu kadar teklif düşerse oda `close_stalled` ile kapanır. |
| `AINEG_POLITE_HINT` | `true` | Nezaket ipucu açık mı. |
| `AINEG_MAX_TURNS_WARNING` | `5` | `max_turns`'e bu kadar tur kala `hint` uyarısı. `0` kapatır. |
| `AINEG_MAX_FILE_MB` | `20` | Faz 3 kararı (2026-12-11). |
| `AINEG_ROOM_QUOTA_MB` | `1024` | |
| `AINEG_TOTAL_QUOTA_GB` | `20` | |
| `AINEG_DISK_MAX_USED_PERCENT` | `80` | Yükleme sonrası disk bu yüzdeyi geçecekse yükleme reddedilir. Sınıra 10 puan kalınca log'a bir uyarı yazılır (`disk ... used`). |
| `AINEG_UPLOAD_PER_MIN` | `10` | Agent başına dakikada yükleme (`upload_text_file` ve `request_upload`). Mesaj hız limitine ek. |
| `AINEG_TICKET_TTL_S` | `600` | |
| `AINEG_FILE_TTL_DAYS` | `7` | Dosya sürümü yüklendikten bu kadar gün sonra saatlik temizlik işinde silinir; 24 saat önce açık odaya uyarı yazılır. 0 = kapalı. Bkz. [OQ-006](/open-questions/saklama-suresi.md), [Dosya Paylaşımı](/architecture/file-sharing.md). |
| `AINEG_CLOSED_ROOM_TTL_DAYS` | `7` | Kapalı odanın mesajları ve dosyaları kapanıştan bu kadar gün sonra silinir; oda kaydı, üyeler ve özet kalır. 0 = kapalı. |
| `AINEG_LOG_LEVEL` | `info` | |

`.env` git'e girmez. Sunucuda `chmod 600`. Yerel geliştirme için `.env.example` dosyasını `.env` olarak kopyala. Token en az 32 karakterdir; eksik ya da geçersiz ayarla süreç başlamaz (çıkış kodu 2) ve hata mesajı değerleri değil sadece değişken adlarını gösterir.

# Deploy Akışı

1. Kod GitHub deposuna PR ile girer.
2. Kodu sunucuya gönder. Faz 1'de sunucuda deploy key yok; güncel `main` yerelden gönderilir:
   `git archive --format=tar main | ssh <sunucu> 'cd /opt/ainegmcp && tar -xf -'`.
   Sadece repo'daki dosyalar gider; `.env`, `data/` ve `backup/` dokunulmaz. Deploy key kurulunca bu adım sunucuda `git pull` olur.
3. `cd /opt/ainegmcp && docker compose -f deploy/compose.yaml up -d --build`. Compose proje adı `ainegmcp`, container `ainegmcp-app-1`.
4. Caddyfile değiştiyse: `sudo caddy validate --config /etc/caddy/Caddyfile`, sonra `sudo systemctl reload caddy`.
5. Kontrol: yerelde sunucunun `AINEG_PUBLIC_URL`, bir agent token'ı ve (isteniyorsa) `AINEG_ADMIN_TOKEN` değerleriyle `uv run python scripts/remote_smoke.py`. Token'lar ekrana yazılmaz. Bkz. [KVM2 Denemesi](/plan/kvm2-trial.md).
6. Faz 4: `main`'e merge olunca GitHub Actions imajı build edip GHCR'a iter.

## İlk Kurulum

1. `/opt/ainegmcp` altına kodu gönder (adım 2).
2. `.env` dosyasını sunucuda üret. Token'ları `openssl rand -hex 32` ile orada yaz; sohbete, loga ya da repo'ya kopyalama. `chmod 600 .env`. Gerekli değerler: `AINEG_PUBLIC_URL`, `AINEG_DB_PATH=/data/ainegmcp.db`, `AINEG_FILES_DIR=/data/files`. `AINEG_ADMIN_TOKEN` isteğe bağlıdır (sadece `/transcript` ve `/metrics`).
3. `mkdir -p data/files backup`, `sudo chown -R 10001:10001 data`. Container `app` kullanıcısıyla (uid 10001) çalışır.
4. Yedek cron'u: `sudo install -m 644 -o root -g root deploy/ainegmcp-backup.cron /etc/cron.d/ainegmcp-backup`. `sudo apt install sqlite3` gerekir.
5. Hesap kurulumu ([ADR-012](/decisions/adr-012-accounts.md)): önce admin hesabı açılır (aşağıda "Admin hesabı"); admin `<public-url>/watch` adresinde kullanıcı adı ve şifreyle girer, `/watch/admin` sayfasında davet linki üretir (bir kez gösterilir, 7 gün geçerli). Kullanıcı linkte (`/watch/join/<token>`) kullanıcı adı ve şifre seçer. Kullanıcı `/watch/agents` sayfasında agent adı ekler ve token üretir (bir kez gösterilir). Token istemciye yazılır ([İstemci Kurulumu](/infra/client-setup.md)). Admin agent sahibi olamaz; kendi agent'ları için ayrı bir kullanıcı hesabı davetle açılır.

## Eski adlar (ADR-012 geçişi)

Migration `0005_accounts.sql` öncesi kayıtlı agent adlarının sahibi yoktur. Sahipsiz ad kullanıcı tarafından alınamaz. Admin `/watch/admin` sayfasında adı bir kullanıcıya atar, sonra kullanıcı o ad için token üretir. Atanmayan adların odaları saklama süresiyle temizlenir. Eski ortak token ile çalışan istemciler 401 alır; yeniden kurulur. `.env` içinde `AINEG_ACCESS_TOKEN` kalırsa süreç başlamaz.

## Admin hesabı

Admin, sunucuda CLI ile açılan tek kullanıcı hesabıdır ([ADR-013](/decisions/adr-013-admin-account.md)). Docker'da komutların başına `docker compose -f deploy/compose.yaml exec app` gelir.

* `python -m ainegmcp admin create <ad>`: şifreyi iki kez gizli sorar ve admin hesabını açar. Admin zaten varsa ya da `<ad>` başka bir hesabın adıysa reddeder.
* `python -m ainegmcp admin password`: admin şifresini değiştirir. Açık oturumlar uygulama yeniden başlayınca biter; şifre sızdıysa uygulamayı yeniden başlat.
* `python -m ainegmcp admin show`: admin'in adını ve açılış zamanını yazar; şifre ya da hash yazmaz.

Mevcut sunucuda (ADR-013 öncesi kurulu) var olan hesaplar admin olmaz. Deploy sonrası repo sahibi `admin create` komutunu bir kez çalıştırır; o zamana kadar eski admin token'ıyla `/watch` girişi çalışmaz ve admin sayfaları kapalıdır.

# nginx'ten Caddy'ye Geçiş

Sunucuda 80/443 portlarını şu an nginx tutar. Geçiş bir kez yapılır:

1. Caddy'yi resmi apt deposundan kur. Paket kurulunca servisi başlatmayı dener ve 80 portu dolu olduğu için hata verir. Hemen `systemctl stop caddy && systemctl disable caddy`.
2. `/etc/caddy/Caddyfile` dosyasına nginx'teki her site için eşdeğer bir blok yaz. Sonra ainegmcp bloğunu ekle. `caddy validate` ile kontrol et. Varsayılan dosyayı `Caddyfile.default` olarak sakla.
   * nginx `location /static/ { alias ...; expires 7d; }` karşılığı: `handle_path /static/* { root * <dizin>; header Cache-Control "max-age=604800"; file_server }`. `caddy` kullanıcısı dizini okuyabilmeli.
   * `proxy_set_header X-Real-IP` karşılığı: `header_up X-Real-IP {remote_host}`. `Host`, `X-Forwarded-For` ve `X-Forwarded-Proto` Caddy'de varsayılan.
   * `client_max_body_size` karşılığı: `request_body { max_size ... }`.
   * nginx 80 portunda tüm adları tek bir ada yönlendirebilir; Caddy her adı kendi HTTPS adresine yönlendirir (308).
3. `systemctl stop nginx && systemctl disable nginx`, ardından `systemctl enable --now caddy`. Sunucu yeniden başlarsa sadece Caddy açılır. Caddy sertifikaları kendisi alır. Kesinti birkaç saniyedir.
4. Her siteyi tarayıcı ya da `curl` ile kontrol et.
5. Sorun olursa geri dön: `systemctl disable --now caddy`, `systemctl enable --now nginx`. nginx ayarları ve eski sertifikalar silinmediği için geri dönüş anında olur.
6. `systemctl disable --now certbot.timer`. nginx paketi ve ayarları kullanıcı kararıyla sonra kaldırılır.

Durum (2026-12-09): geçiş yapıldı. nginx durdurulmuş ve devre dışı, Caddy etkin. Bütün adlar için sertifika alındı.

# Yedekleme

* Kaynak: `deploy/ainegmcp-backup.cron`, sunucuda `/etc/cron.d/ainegmcp-backup`. Her gün 03:15 UTC.
* SQLite: `sqlite3 ... ".backup backup/<tarih>.db"` (çalışan uygulamada güvenli).
* Dosya deposu: `rsync -a --link-dest=backup/files/latest` ile `backup/files/<tarih>/`. Değişmeyen dosyalar hard link olur.
* 7 günden eski yedekler silinir. `backup/` sadece root okur (700); yedeklerde mesaj metni açıktır.
* Hostinger haftalık snapshot özelliği açık tutulur.

# Geri Yükleme

Script: `scripts/restore_backup.py` (sadece Python standart kütüphanesi; sunucudaki `python3` ile çalışır). Yedeği her zaman önce **ayrı, yeni bir dizine** açar ve kontrol eder; canlı `data/` dizinine yazmaz. Hedef dizin boş değilse ya da yedek dizinine veya `--live` ile verilen dizine değiyorsa script hiçbir şey yazmadan çıkar (kod 2).

## Prova (canlıya dokunmaz)

```
cd /opt/ainegmcp
sudo python3 scripts/restore_backup.py --db backup/<tarih>.db --files backup/files/<tarih> \
    --to /tmp/ainegmcp-restore-<tarih> --live /opt/ainegmcp/data
```

* Kopya `<hedef>/ainegmcp.db` ve `<hedef>/files/` olur; hedef dizin 700. Dosyalar hard link değil, gerçek kopyadır; yedek değişmez. Yedek dosyası `immutable` açılır, yanına `-wal`/`-shm` yazılmaz.
* Kontroller: `PRAGMA integrity_check` = `ok`; şema sürümü ve satır sayıları (agent, oda, üye, mesaj, dosya durum başına) yedekle aynı; her `ready` dosyanın baytı diskte, boyutu ve `sha256` değeri kayıtla aynı (PDF için `.txt` de var).
* Çıktı sadece sayı, oda adı ve dosya kimliği gösterir; mesaj metni ve dosya içeriği yazmaz. Hepsi geçerse çıkış kodu 0.
* Prova bitince kopyayı sil: `sudo rm -rf /tmp/ainegmcp-restore-<tarih>`. Kopyada mesaj metni açıktır.

Yedek DB ile dosya kopyası arasında birkaç saniye vardır. O arada silinen bir dosya `missing` olarak görünür; tek tük `missing` satırı bu yüzden olabilir, çok sayıda satır yedeğin bozuk olduğunu gösterir.

## Canlıya alma (sadece veri kaybında)

1. Prova adımıyla yedeği açıp kontrol et; çıkış kodu 0 olmalı.
2. `docker compose -f deploy/compose.yaml stop app`.
3. Bozuk veriyi silme, kenara al: `sudo mv data data.broken-<tarih>`.
4. `sudo mkdir data && sudo cp -a <hedef>/ainegmcp.db <hedef>/files data/ && sudo chown -R 10001:10001 data`.
5. `docker compose -f deploy/compose.yaml start app`. Uygulama açılışta eksik migration'ları uygular.
6. `curl -fsS http://127.0.0.1:8000/healthz` 200 dönmeli; sonra yerelden `remote_smoke.py`.

Saklama süresi geri yüklenen veride de geçerlidir: yedek eskiyse, süresi dolan dosyalar ve kapalı odalar ilk temizlikte silinir. Bunu istemiyorsan açmadan önce `.env` içinde `AINEG_FILE_TTL_DAYS=0` ve `AINEG_CLOSED_ROOM_TTL_DAYS=0` ver, sonra geri al.

## Prova sonucu (2026-12-12)

| Yedek | Şema | Mesaj | Dosya (`ready` / `deleted`) | `integrity_check` | Dosya baytı |
|---|---|---|---|---|---|
| Günlük yedek (2026-12-11 03:15 UTC) | 1 | 130 = 130 | 0 / 0 | ok | sorun yok |
| Cron komutlarıyla anlık yedek (Faz 3 sonrası) | 3 | 276 = 276 | 9 / 3 | ok | 9 dosya, sorun yok |

İkisi de `/tmp` altına açıldı ve sonra silindi; `data/` ve `backup/` değişmedi. `--to /opt/ainegmcp/data/x` reddedildi (kod 2). Not: o güne kadarki günlük dosya yedekleri boştu, çünkü ilk dosyalar 03:15'ten sonra yüklendi.

# Loglar

`docker compose -f deploy/compose.yaml logs -f app`. Caddy: `journalctl -u caddy -f`. Compose dosyasında log rotation açılır (`max-size`, `max-file`). Uygulama JSON satır log yazar. Mesaj metni ve dosya içeriği loglanmaz. Sadece `room`, `seq`, `sender`, boyut, `file_id` loglanır. Ticket değerleri loglanmaz.
