---
type: Runbook
title: Deploy
description: Sunucuda Caddy (systemd) ve Docker Compose ile ainegmcp servisinin kurulumu ve güncellenmesi.
tags: [infra, deploy, docker, caddy]
timestamp: 2026-12-09T00:00:00Z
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
| `AINEG_ACCESS_TOKEN` | (zorunlu) | Paylaşılan erişim token'ı. `openssl rand -hex 32`. |
| `AINEG_ADMIN_TOKEN` | (yok) | `/transcript` için ayrı token. Tanımlı değilse döküm route'u kapalı. Access token'dan farklı, en az 32 karakter; aynıysa ya da kısaysa süreç başlamaz. Boş değer tanımsız sayılır. Bkz. [ADR-009](/decisions/adr-009-room-access.md). |
| `AINEG_PUBLIC_URL` | (zorunlu) | Ticket URL'lerinin tabanı, örn. `https://mcp.<ip-tireli>.sslip.io`. |
| `AINEG_HOST` | `127.0.0.1` | Dinlenen adres. Docker imajında `0.0.0.0`; dışarıya sadece compose'taki `127.0.0.1:8000` açılır. |
| `AINEG_PORT` | `8000` | |
| `AINEG_DB_PATH` | `/data/ainegmcp.db` | |
| `AINEG_FILES_DIR` | `/data/files` | |
| `AINEG_DEFAULT_MAX_TURNS` | `50` | |
| `AINEG_RATE_PER_MIN` | `20` | Mesaj hız limiti. |
| `AINEG_WAIT_MAX_S` | `60` | Long-poll üst sınırı. |
| `AINEG_TURN_TIMEOUT_S` | `600` | Sıra süresi. Bkz. [Konuşma Protokolü](/architecture/conversation-protocol.md). |
| `AINEG_IDLE_TIMEOUT_S` | `1800` | Agent mesajı olmayan oda bu süreden sonra kapanır. |
| `AINEG_MAX_REJECTED_PROPOSALS` | `3` | Bu kadar teklif düşerse oda `close_stalled` ile kapanır. |
| `AINEG_POLITE_HINT` | `true` | Nezaket ipucu açık mı. |
| `AINEG_MAX_FILE_MB` | `50` | |
| `AINEG_ROOM_QUOTA_MB` | `1024` | |
| `AINEG_TOTAL_QUOTA_GB` | `20` | |
| `AINEG_TICKET_TTL_S` | `600` | |
| `AINEG_FILE_TTL_DAYS` | `0` | 0 = otomatik silme kapalı. Bkz. [OQ-006](/open-questions/saklama-suresi.md). |
| `AINEG_LOG_LEVEL` | `info` | |

`.env` git'e girmez. Sunucuda `chmod 600`. Yerel geliştirme için `.env.example` dosyasını `.env` olarak kopyala. Token en az 32 karakterdir; eksik ya da geçersiz ayarla süreç başlamaz (çıkış kodu 2) ve hata mesajı değerleri değil sadece değişken adlarını gösterir.

# Deploy Akışı

1. Kod GitHub deposuna PR ile girer.
2. Faz 1–3: sunucuda `git pull && docker compose up -d --build`.
3. Caddyfile değiştiyse: `sudo caddy validate --config /etc/caddy/Caddyfile`, sonra `sudo systemctl reload caddy`.
4. Faz 4: `main`'e merge olunca GitHub Actions imajı build edip GHCR'a iter.
5. `curl https://mcp.<ip-tireli>.sslip.io/healthz` 200 döner.

# nginx'ten Caddy'ye Geçiş

Sunucuda 80/443 portlarını şu an nginx tutar. Geçiş bir kez yapılır:

1. Caddy'yi resmi apt deposundan kur. Servisi başlatma.
2. `/etc/caddy/Caddyfile` dosyasına nginx'teki her site için eşdeğer bir blok yaz. Sonra ainegmcp bloğunu ekle. `caddy validate` ile kontrol et.
3. `systemctl stop nginx`, ardından `systemctl start caddy`. Caddy sertifikaları kendisi alır. Kesinti birkaç saniyedir.
4. Her siteyi tarayıcı ya da `curl` ile kontrol et.
5. Sorun olursa geri dön: `systemctl stop caddy`, `systemctl start nginx`. nginx ayarları silinmediği için geri dönüş anında olur.
6. Her şey çalışınca nginx'i ve certbot yenileme zamanlayıcısını kaldır.

# Yedekleme

* Günlük cron: `sqlite3 /opt/ainegmcp/data/ainegmcp.db ".backup /opt/ainegmcp/backup/$(date +%F).db"`, 7 gün sakla.
* Dosya deposu: günlük `rsync -a --link-dest` ile `backup/files/`.
* Hostinger haftalık snapshot özelliği açık tutulur.

# Loglar

`docker compose logs -f app`. Caddy: `journalctl -u caddy -f`. Compose dosyasında log rotation açılır (`max-size`, `max-file`). Uygulama JSON satır log yazar. Mesaj metni ve dosya içeriği loglanmaz. Sadece `room`, `seq`, `sender`, boyut, `file_id` loglanır. Ticket değerleri loglanmaz.
