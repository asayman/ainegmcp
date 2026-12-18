---
type: Repository Layout
title: Proje Yapısı
description: Kod fazında oluşturulacak klasör düzeni.
tags: [plan, repo]
timestamp: 2026-12-09T22:00:00Z
---

```
ainegmcp/
├── .github/
│   ├── workflows/ci.yml     # CI: uv sync, ruff, mypy ve pytest
│   ├── CODEOWNERS           # Her değişiklik repo sahibinin onayını ister
│   ├── ISSUE_TEMPLATE/bug.md
│   └── pull_request_template.md
├── docs/                    # Bu OKF paketi
├── inbox/                   # Gelen referans dosyaları (git'e girmez)
├── src/ainegmcp/
│   ├── __main__.py          # uvicorn başlatma
│   ├── config.py            # env ayarları
│   ├── app.py               # Starlette app: /mcp, /files, /transcript, /healthz, auth middleware
│   ├── mcp_server.py        # MCPServer (FastMCP) tool ve prompt tanımları
│   ├── service.py           # Mesaj ve oda iş kuralları, limitler
│   ├── protocol.py          # Konuşma protokolü: sıra, intent durum makinesi, zaman aşımları
│   ├── errors.py            # ServiceError (hata kodları)
│   ├── transcript.py        # /transcript dökümü: Markdown ve JSON
│   ├── files.py             # Dosya servisi: ticket, depolama, metin çıkarma, kota
│   ├── hub.py               # Oda başına asyncio.Condition
│   ├── db.py                # SQLite erişimi
│   ├── accounts.py          # Şifre hash'i (scrypt), agent ve link token'ı, token hash'i
│   ├── migrations/          # NNNN_*.sql, PRAGMA user_version ile sırayla uygulanır
│   └── prompts/agent-loop.md  # conversation_loop prompt metni, paketle gelir
├── scripts/
│   ├── closing_report.py    # Kapanış ölçümleri (transcript JSON)
│   ├── local_trial.sh       # Yerel deneme: Claude Code oturum klasörleri, döküm raporu
│   └── remote_smoke.py      # Deploy sonrası smoke testi (T-01 – T-05, T-16, T-17)
├── tests/
├── deploy/
│   ├── Caddyfile            # Sunucudaki /etc/caddy/Caddyfile için ainegmcp bloğu
│   ├── ainegmcp-backup.cron # /etc/cron.d/ainegmcp-backup kaynağı
│   └── compose.yaml         # Proje adı ainegmcp, sadece app servisi
├── Dockerfile
├── pyproject.toml
├── AGENTS.md                # Tüm agent'lar için ortak kurallar
├── GEMINI.md                # Gemini CLI: AGENTS.md import
├── CLAUDE.md                # AGENTS.md import + Claude Code'a özel kurallar
├── CONTRIBUTING.md          # Katkı akışı: fork, issue, PR, merge, deploy
├── README.md                # Tanıtım (EN); README.tr.md (TR)
├── SECURITY.md              # Güvenlik açığı bildirme yolu, desteklenen sürümler
├── LICENSE                  # Apache-2.0
└── NOTICE                   # Atıf bildirimi
```

Teknoloji seçimi: [ADR-002](/decisions/adr-002-stack.md).
