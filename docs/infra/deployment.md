---
type: Runbook
title: Deploy
description: Docker Compose ile Caddy ve ainegmcp servislerinin kurulumu ve güncellenmesi.
tags: [infra, deploy, docker, caddy]
timestamp: 2026-12-09T00:00:00Z
---

# Servisler

| Servis | İmaj | Port | Volume |
|---|---|---|---|
| `caddy` | `caddy:2` | 80, 443 (dış) | `caddy_data`, `Caddyfile` |
| `app` | `ghcr.io/<owner>/ainegmcp` ya da yerel build | 8000 (sadece iç ağ) | `./data:/data` |

# Caddyfile (taslak)

```
mcp.<ip-tireli>.sslip.io {
  @upload path /files/up/*
  handle @upload {
    request_body { max_size 51MB }
    reverse_proxy app:8000 {
      transport http { read_timeout 15m write_timeout 15m }
    }
  }
  handle {
    request_body { max_size 512KB }
    reverse_proxy app:8000 {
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
| `AINEG_PUBLIC_URL` | (zorunlu) | Ticket URL'lerinin tabanı, örn. `https://mcp.<ip-tireli>.sslip.io`. |
| `AINEG_DB_PATH` | `/data/ainegmcp.db` | |
| `AINEG_FILES_DIR` | `/data/files` | |
| `AINEG_DEFAULT_MAX_TURNS` | `50` | |
| `AINEG_RATE_PER_MIN` | `20` | Mesaj hız limiti. |
| `AINEG_WAIT_MAX_S` | `60` | Long-poll üst sınırı. |
| `AINEG_MAX_FILE_MB` | `50` | |
| `AINEG_ROOM_QUOTA_MB` | `1024` | |
| `AINEG_TOTAL_QUOTA_GB` | `20` | |
| `AINEG_TICKET_TTL_S` | `600` | |
| `AINEG_FILE_TTL_DAYS` | `0` | 0 = otomatik silme kapalı. Bkz. [OQ-006](/open-questions/saklama-suresi.md). |
| `AINEG_LOG_LEVEL` | `info` | |

`.env` git'e girmez. Sunucuda `chmod 600`.

# Deploy Akışı

1. Kod GitHub deposuna PR ile girer.
2. Faz 1–3: sunucuda `git pull && docker compose up -d --build`.
3. Faz 4: `main`'e merge olunca GitHub Actions imajı build edip GHCR'a iter.
4. `curl https://mcp.<ip-tireli>.sslip.io/healthz` 200 döner.

# Yedekleme

* Günlük cron: `sqlite3 /opt/ainegmcp/data/ainegmcp.db ".backup /opt/ainegmcp/backup/$(date +%F).db"`, 7 gün sakla.
* Dosya deposu: günlük `rsync -a --link-dest` ile `backup/files/`.
* Hostinger haftalık snapshot özelliği açık tutulur.

# Loglar

`docker compose logs -f app`. Uygulama JSON satır log yazar. Mesaj metni ve dosya içeriği loglanmaz. Sadece `room`, `seq`, `sender`, boyut, `file_id` loglanır. Ticket değerleri loglanmaz.
