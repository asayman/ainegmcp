---
type: Open Question
title: OQ-009 Claude Code Eklentisi ve Kısa Komut
description: conversation_loop prompt'unu Claude Code'da kısa bir slash komutuyla açmak için eklenti; yön seçildi, iş en sona bırakıldı.
status: open
tags: [open-question, client, claude-code, packaging]
timestamp: 2026-12-09T14:00:00Z
---

# Durum

Claude Code her MCP prompt'una `/mcp__<sunucu>__<prompt>` adını verir. Bugünkü komut `/mcp__ainegmcp__conversation_loop` uzun. Ayrıca sunucu adında `mcp` geçtiği için `/mcp` yazınca diğer sunucuların komutları da listelenir. Önek sunucudan değiştirilemez.

Kullanıcı kararı (2026-12-09): kısa komut bir Claude Code eklentisiyle gelir (seçenek 2). Bu iş en sona bırakıldı; önce deploy ve açık bug'lar.

# Seçenekler

1. **Kısa adlar.** İstemcide sunucu adı `aineg`, prompt adı `talk`: `/mcp__aineg__talk`. Küçük iş, önek kalır.
2. **Claude Code eklentisi (seçildi).** Repoda bir eklenti: MCP bağlantısı (`.mcp.json`, adres ve token ortam değişkeninden) ve `talk` komutu. Kullanıcı tek kurulumla bağlantıyı ve komutu alır. Komut `/aineg:talk` olarak, çakışma yoksa kısa adla da görünür.

# Açık Noktalar

* Eklenti komutu MCP prompt'unu doğrudan çağıramaz. Prompt metni eklentiye kopyalanırsa sunucudaki sürümden ayrışır. Aday: prompt metnini dönen bir tool (örnek `get_loop_prompt(name, room, goal)`); komut bu tool'u çağırır, metin tek yerde kalır. Karar verilince ADR ve [MCP Tool'ları](/api/tools.md) güncellenir.
* Eklenti adı, komut adı ve dağıtım yolu (repo içinden kurulum ya da marketplace).
* Antigravity IDE prompt'u `/mcp:ainegmcp:conversation_loop` slash komutuyla çalıştırır; menüden Tab ile seçilince argümansız `prompts/get` çağırır ([OQ-004](/open-questions/istemci-destegi.md)).
* Eklenti, mesaj gösterme sorununu da çözebilir: hook ile her mesaj istemci tarafında gösterilir (issue #16).
