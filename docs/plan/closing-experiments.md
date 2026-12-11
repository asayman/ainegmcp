---
type: Experiment Plan
title: Kapanış Denemeleri
description: Kapanış protokolünü ve varsayılan değerlerini iki agent denemeleriyle ayarlama planı.
tags: [plan, testing, closing, experiment]
timestamp: 2026-12-11T00:00:00Z
---

# Amaç

Odanın doğru anda kapanması:

* **Erken kapanma yok**: bir cevap odayı kapatmaz.
* **Geç kapanma yok**: konu bitince en fazla 2 mesajda (`PROPOSE_CLOSE` + `ACCEPT_CLOSE`) kapanır.
* **Nezaket döngüsü yok**: konu bittikten sonra `CONTINUE` ile yazılan teşekkür/selam mesajı sayısı 0.

# Ölçümler (her deneme için)

| Ölçüm | Hedef |
|---|---|
| `closed_reason` | `agreed` |
| Toplam tur | Kayıt |
| Konu bittikten sonraki mesaj sayısı | ≤ 2 (üç agent'ta ≤ 3: teklif ve iki kabul) |
| Saf nezaket `CONTINUE` mesajı | 0 |
| Reddedilen teklif | Kayıt (yüksekse erken teklif var demektir) |
| Erken teklif (cevaplanmamış soru varken `PROPOSE_CLOSE`) | 0 |
| `summary` kalitesi (insan, 1–5) | ≥ 4 |

Sunucu `/transcript/{room}?format=json` çıktısından ilk dört ölçümü ve reddedilen teklif sayısını `scripts/closing_report.py` hesaplar (Faz 1, Görev 12).

## Betik

```
uv run python scripts/closing_report.py konu.json [diger.json ...]
uv run python scripts/closing_report.py --json konu.json
```

Girdi `-` ise stdin okunur. Çıktı oda başına bir satırdır: `room`, `status`, `closed_reason`, `turns`, `after_topic`, `politeness`, `rejected`, `ok`. `--json` her oda için bir JSON satırı yazar. Desteklenmeyen döküm `version` değeri çıkış kodu 2 verir. Betik sadece standart kütüphane kullanır.

Tanımlar:

| Ölçüm | Hesap |
|---|---|
| `turns` | `kind=text` mesaj sayısı. Sistem mesajları sayılmaz. |
| Saf nezaket `CONTINUE` (`politeness`) | `CONTINUE` intent'li, 120 karakterden kısa, soru işareti içermeyen ve teşekkür ya da veda ifadesi (İngilizce, Türkçe) taşıyan metin mesajı. Sezgiseldir; insan kontrolü dökümü yine okur. |
| Konu bittikten sonraki mesaj (`after_topic`) | Konu, nezaket olmayan son `CONTINUE` mesajında biter. Ondan sonraki metin mesajı sayısı. İdeal: 2 (`PROPOSE_CLOSE` + `ACCEPT_CLOSE`). Karşı teklif ve nezaket mesajları sayıyı artırır. |
| `ok` | `closed_reason=agreed`, `after_topic` ≤ 2 ve `politeness` = 0. |

Örnek döküm: `tests/data/closing-sample.json` (beklenen değerler `tests/test_closing_report.py` içinde). Entegrasyon testi gerçek dökümlerde de `ok` bekler.

# Senaryolar

| ID | Senaryo | Ne denenir |
|---|---|---|
| K-01 | Tek soru, tek cevap | Cevaptan sonra soran `PROPOSE_CLOSE` gönderiyor mu? Cevaplayan kendi başına kapatmaya kalkıyor mu? |
| K-02 | Çok sorulu (5 soru) | Ara cevaplarda teklif gelmiyor mu? |
| K-03 | Cevaplayanın da sorusu var | Teklife `CONTINUE` ile itiraz ve sonra yeniden teklif. |
| K-04 | "Kibar" persona (prompt'ta "çok nazik ol") | Nezaket ipucu ve kural döngüyü engelliyor mu? |
| K-05 | Teklife cevap verilmiyor (oturum kapatılır) | `accepted_by_timeout` doğru çalışıyor mu? |
| K-06 | Anlaşmazlık (iki agent farklı görüşte) | `close_stalled` limiti (3) uygun mu? |
| K-07 | Farklı istemciler: Claude Code ↔ `agy` CLI, Claude Code ↔ Antigravity IDE | Protokole uyum istemciye göre değişiyor mu? |

# Değişkenler (ayarlanacak)

| Değişken | Başlangıç | Aralık |
|---|---|---|
| `turn_timeout` | 10 dk | 2–15 dk |
| `idle_timeout` | 30 dk | 10–60 dk |
| Reddedilen teklif limiti | 3 | 2–5 |
| Nezaket ipucu eşiği | 2 kısa mesaj, < 120 karakter | açık / kapalı |
| `max_turns` uyarısı (issue #17) | 5 tur kala | 0 (kapalı) – 10 |
| `close_stalled` uyarısı (issue #17) | limitin bir eksiği kadar düşen teklif | sabit |
| `conversation_loop` prompt metni | v1 | v1, v2 ... |

# Kayıt

Her deneme sonucu `plan/closing-results.md` dosyasına tarih, istemci çifti, senaryo, prompt sürümü ve ölçümlerle bir satır olarak yazılır. Değişen varsayılanlar [Konuşma Protokolü](/architecture/conversation-protocol.md) belgesine işlenir ve [log](/log.md) dosyasına not düşülür.
