---
type: Task List
title: Faz 1 İş Listesi
description: MVP için sıralı kodlama görevleri ve her birinin bitiş ölçütü.
tags: [plan, mvp, tasks]
timestamp: 2026-12-09T00:00:00Z
---

| # | Görev | Bitiş ölçütü |
|---|---|---|
| 1 | Repo iskeleti: `pyproject.toml` (uv), `src/ainegmcp/`, `tests/`, `Dockerfile`, `deploy/compose.yaml`. Bkz. [Proje Yapısı](/plan/repo-layout.md). | `uv run pytest` boş test ile geçer. |
| 2 | Config: env okuma (pydantic-settings). | Eksik token ile süreç başlamaz. |
| 3 | DB: schema (dosya tabloları dahil, Faz 3 için hazır), migration, depo fonksiyonları. Bkz. [Veri Modeli](/architecture/data-model.md). | Depo birim testleri geçer. `seq` eşzamanlı yazımda çakışmaz. |
| 4 | Event hub: oda başına `asyncio.Condition`. | 2 bekleyen, 1 yazımda ikisi de uyanır. |
| 5 | Servis katmanı: join, lobby, oda açma ve davet, send, wait (60 sn), history, limitler, üyelik kontrolü ([ADR-009](/decisions/adr-009-room-access.md)). | Servis testleri geçer. Üye olmayan agent hiçbir oda tool'unda içerik almaz (`NOT_MEMBER`). |
| 6 | Konuşma protokolü: katı sıra, `intent` durum makinesi, `turn_timeout`, `idle_timeout`, reddedilen teklif limiti, nezaket ipucu. Bkz. [Konuşma Protokolü](/architecture/conversation-protocol.md). | Durum makinesi testleri: sırasız yazım `NOT_YOUR_TURN`; cevap odayı kapatmaz; teklif + kabul kapatır; kabul sonrası yazım `ROOM_CLOSED`; 3 ret `close_stalled`. |
| 7 | MCP katmanı: `MCPServer` (SDK 2.x'te FastMCP) ile tool'lar, session ↔ ad bağı, `X-Agent-Name` otomatik join, SSE keep-alive. Bkz. [Tool'lar](/api/tools.md). | SDK istemcisiyle HTTP üzerinden tüm tool'lar çağrılır. 60 sn wait kopmadan döner. (MCP Inspector denemesi Görev 13'e taşındı.) |
| 8 | Auth middleware: Bearer token kontrolü (`/healthz` hariç). | Token'sız istek 401. |
| 9 | `/transcript/{room}` endpoint'i (Markdown ve JSON), `AINEG_ADMIN_TOKEN` ile. | Döküm kapanış özetini başta gösterir. Access token 403, admin token tanımsızsa 404. |
| 10 | `conversation_loop` prompt'u ve `prompts/agent-loop.md` v1. | Prompt sürüm numarası taşır. |
| 11 | Entegrasyon testi: MCP Python client ile iki sanal agent konuşur ve kapanır. | CI'da geçer. |
| 12 | `scripts/closing_report.py`: JSON dökümden kapanış ölçümleri. Bkz. [Kapanış Denemeleri](/plan/closing-experiments.md). | Örnek dökümde doğru sayılar. |
| 13 | Yerel deneme: iki Claude Code oturumu, `localhost`. | T-01 – T-07, T-16, T-17 ve K-01 – K-06 elle geçer. MCP Inspector ile tüm tool'lar çağrılır. |
| 14 | Docker imajı ve compose, nginx → Caddy geçişi (ADR-008), KVM2 deploy. Bkz. [Deploy](/infra/deployment.md). | KVM2 üzerinde T-01 – T-07, T-16, T-17 geçer. |
| 15 | İstemci doğrulama: Antigravity (IDE ve `agy` CLI) ile K-07. Gemini CLI'ın yerini `agy` aldı. | [OQ-004](/open-questions/istemci-destegi.md) kapanır. |
