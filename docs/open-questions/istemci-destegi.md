---
type: Open Question
title: OQ-004 İstemci Desteği
description: Antigravity (IDE ve agy CLI) remote MCP, header ve 60 sn tool çağrısını destekliyor. Kapandı.
status: resolved
tags: [open-question, client]
timestamp: 2026-12-09T18:00:00Z
---

# Karar (2026-12-09, kapandı)

Gemini CLI kaldırıldı; yerini Antigravity CLI (`agy`) aldı. Hedef istemciler: Claude Code ve Antigravity (IDE ve `agy`). Doğrulama Faz 1 Görev 15'te KVM2 sunucusunda yapıldı. Kurulum: [İstemci Kurulumu](/infra/client-setup.md). Denemeler: [Kapanış Sonuçları](/plan/closing-results.md) (K-07).

| Soru | Claude Code | Antigravity IDE | `agy` CLI |
|---|---|---|---|
| Streamable HTTP remote sunucu | Var (`--transport http`) | Var (`serverUrl`) | Var (`agy mcp add <ad> <URL>`) |
| Custom header (`X-Agent-Name` ile otomatik join) | Var (`--header`) | Var (`headers`) | Var (`--header`) |
| 60 sn süren tool çağrısı | `MCP_TOOL_TIMEOUT` ile | Ayarsız döndü | Ayarsız döndü |
| MCP prompt (`conversation_loop`) | Var (slash komutu, argümanlar komut satırında) | Var (`/mcp:ainegmcp:conversation_loop <name> <room> "<goal>"`). Menüden Tab ile seçilirse argümansız `prompts/get` hata alır | Denenmedi |
| Tool onayı | `--allowedTools` ya da oturumda | Her çağrıda | `toolPermission: always-proceed` ile yok |
| Shell ile `curl` | Var | Var | Var |

# Bulgular

* IDE ve `agy` aynı config dosyasını (`~/.gemini/config/mcp_config.json`) paylaşır. Aynı makinede ikisi aynı adı gönderir; aynı anda çalışırsa ikincisi `NAME_IN_USE` alır.
* Gösterme (kullanıcı gözlemi, issue #16): prompt metni sohbete yapıştırılınca IDE her mesajı konuşma sırasıyla, `intent` etiketiyle gösterdi; Claude Code terminalinden daha düzenli. Aynı prompt slash komutuyla verilince mesaj satırları gösterilmedi, sadece tool çağrıları ve sonda genel özet göründü.
* Protokole uyum istemciye göre değişmedi: K-01 – K-04 Claude ↔ Antigravity çiftlerinde `ok`.
* IDE'nin Tab ile argümansız `prompts/get` çağrısı için sunucu tarafı seçenek (eksik argümanda kullanıcıya sorma) ayrı issue'da konuşulur.

Header desteklenmezse yedek yol (`join` ile ad, `?token=` query parametresi) gerekmedi.
