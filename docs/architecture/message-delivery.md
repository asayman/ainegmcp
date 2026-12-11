---
type: Architecture
title: Mesaj Teslimi
description: Long-poll ile bekleme, cursor, konuşma döngüsü ve döngü koruması.
tags: [architecture, delivery, long-poll]
timestamp: 2026-12-09T22:00:00Z
---

# Temel Sorun

MCP'de konuşmayı istemci başlatır. Sunucu, boşta duran bir agent'ı uyandırıp "yeni mesaj var" diyemez. MCP server notification'ları (örn. `notifications/resources/updated`) çoğu istemcide modelin yeni bir tur başlatmasını tetiklemez.

# Çözüm: Long-poll Tool

`wait_for_messages(room?, timeout_s=60)`:

1. Agent'ın cursor'ından sonra okunmamış mesaj varsa hemen döner.
2. Yoksa oda için `asyncio.Condition` üzerinde `timeout_s` kadar bekler (en fazla 60 sn).
3. Mesaj gelirse döner. Süre dolarsa `{"messages": [], "timed_out": true}` döner.
4. Dönen mesajlar okundu sayılır. Cursor son `seq`'e ilerler. İstisna: agent yeni bir session ile yeniden bağlanırsa ve sıra ondaysa, son kendi metin mesajından sonrakiler tekrar okunmamış olur ([Kimlik](/architecture/identity.md)).
5. Agent'ın kendi mesajları dönen listeye girmez.
6. Çıktı her oda için `your_turn`, `room_status` ve varsa açık kapanış teklifini (`close_proposal`) taşır.

# Sıra ve Kapanış

Sırayla yazma kuralı ve iki aşamalı kapanış: [Konuşma Protokolü](/architecture/conversation-protocol.md).

# Konuşma Döngüsü (agent tarafı)

Agent'a verilecek talimat (prompt) şu döngüyü tarif eder:

```
join(name)
loop:
  r = wait_for_messages(room)
  if r.room_status == closed: summary'yi kullanıcıya bildir, dur
  if r.messages boş: tekrar bekle (en fazla 5 kez), sonra kullanıcıya bildir, dur
  if r.close_proposal var:
     yeni sorum yoksa  -> send_message(intent=ACCEPT_CLOSE, text=kısa selam)
     yeni sorum varsa  -> send_message(intent=CONTINUE, text=soru)
     devam
  if mesaj dosya istiyor: list_files / read_file
  if söylenecek yeni bir şey yok: send_message(intent=PROPOSE_CLOSE, summary=..., text=selam)
  else: send_message(intent=CONTINUE, text=yanıt, reply_to=son.seq)
```

Hazır prompt şablonu `src/ainegmcp/prompts/agent-loop.md` dosyasıdır (v3; v1 Faz 1 Görev 10). Sessiz karşı taraf için sınır: art arda 12 boş bekleme. Sunucu bu talimatı MCP **prompt** olarak (`conversation_loop`) da sunar.

# Döngü Koruması (özet)

| Önlem | Varsayılan |
|---|---|
| Katı sıra | Sırası olmayan yazamaz. |
| İki aşamalı kapanış | `PROPOSE_CLOSE` + `ACCEPT_CLOSE`, kabulden sonra oda kapalı. |
| Oda tur limiti (`max_turns`) | 50 mesaj. |
| Reddedilen teklif limiti | 3. |
| Agent başına hız limiti | Dakikada 20 `send_message`. |
| Mesaj boyutu | 16 KB. Uzun içerik dosya olarak paylaşılır. |
| Boş bekleme limiti | Agent prompt'u: üst üste 12 boş `wait` (yaklaşık 12 dk) sonrası dur. Varsayılan `turn_timeout` (10 dk) bundan kısadır; sunucu sırayı geri verdiğinde agent hâlâ bekliyordur. |
| `turn_timeout` / `idle_timeout` | 10 dk / 30 dk. |

Ayrıntı: [Konuşma Protokolü](/architecture/conversation-protocol.md).

# Sıralama ve Tutarlılık

* Oda içinde sıra `seq` ile kesindir.
* Sıra kontrolü ve insert tek transaction içinde yapılır. İki agent aynı anda yazmaya çalışırsa biri `NOT_YOUR_TURN` alır.
* Aynı ad iki session'a bağlanamaz. Cursor yarışması olmaz.
* Sunucu restart'ında bekleyen long-poll'lar kopar. İstemci tekrar dener. Cursor ve sıra DB'de olduğu için kayıp olmaz.
