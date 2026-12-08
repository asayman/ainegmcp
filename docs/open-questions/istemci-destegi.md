---
type: Open Question
title: OQ-004 İstemci Desteği
description: Antigravity ve Gemini CLI'ın remote MCP, header ve 60 sn tool çağrısı desteğinin doğrulanması.
status: open
tags: [open-question, client]
timestamp: 2026-12-09T00:00:00Z
---

# Karar (2026-12-09)

Denemelerde aynı anda üç istemci çalışır: Claude Code, Antigravity, Gemini CLI. Bkz. [İstemci Kurulumu](/infra/client-setup.md).

# Doğrulanacaklar (Faz 1, görev 12)

| Soru | Claude Code | Antigravity | Gemini CLI |
|---|---|---|---|
| Streamable HTTP remote sunucu | Var (`--transport http`) | Doğrulanacak (`serverUrl`) | Var (`httpUrl`) |
| Custom header | Var (`--header`) | Doğrulanacak | Var (`headers`) |
| 60 sn süren tool çağrısı | `MCP_TOOL_TIMEOUT` ile | Doğrulanacak | `timeout` ile |
| Shell ile `curl` | Var | Var | Var |

Header desteklenmezse yedek yol: agent `join` ile ad verir. Token için son çare `?token=` query parametresi (loglarda maskelenir).
