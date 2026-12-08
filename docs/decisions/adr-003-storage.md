---
type: Decision Record
title: ADR-003 Depolama
description: SQLite (WAL) ve bellek içi event hub, tek process.
status: accepted
tags: [adr, storage]
timestamp: 2026-12-09T00:00:00Z
---

# Karar

Kalıcı veri SQLite'ta. Bekleyenleri uyandırma işi bellek içi `asyncio.Condition` ile. Uygulama tek uvicorn worker ile çalışır.

# Gerekçe

* Birkaç agent, saniyede birkaç mesaj. Postgres ve Redis gereksiz yük.
* Tek dosya: yedek ve taşıma kolay.

# Geçiş Yolu

Çok process ya da çok sunucu gerekirse: Postgres + `LISTEN/NOTIFY` ya da Redis pub/sub ile event hub değişir. Servis katmanı arayüzü bu yüzden `hub` ve `db` modüllerini soyutlar.
