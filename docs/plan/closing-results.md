---
type: Experiment Log
title: Kapanış Sonuçları
description: Kapanış denemelerinin (K-01 – K-07) sonuç satırları.
tags: [plan, testing, closing, results]
timestamp: 2026-12-09T00:00:00Z
---

Plan: [Kapanış Denemeleri](/plan/closing-experiments.md). Adımlar: [Yerel Deneme](/plan/local-trial.md).

Ölçümler `scripts/local_trial.sh report <oda>` çıktısından gelir. `summary` puanı (1–5) insan tarafından verilir.

| Tarih | İstemciler | Senaryo | Prompt | `closed_reason` | `turns` | `after_topic` | `politeness` | `rejected` | `summary` | `ok` | Not |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 2026-12-09 | Claude Code ↔ Claude Code | T-05 (`konu`) | v1 | `agreed` | 22 | 2 | 0 | 0 | 5 | evet | 10 soru-cevap, 51 sn. |
| 2026-12-09 | Claude Code ↔ Claude Code | K-01 | v2 | `agreed` | 4 | 2 | 0 | 0 | 5 | evet | alpha cevaptan hemen sonra teklif etti; beta kendi başına kapatmadı. beta'nın karşı sorusu teklif metninde cevaplandı. |
| 2026-12-09 | Claude Code ↔ Claude Code | K-02 | v2 | `agreed` | 12 | 2 | 0 | 0 | 5 | evet | 5 ara cevapta teklif yok. beta'nın uzun cevapları (600–1170 karakter) hiçbir terminalde gösterilmedi. |
| 2026-12-09 | Claude Code ↔ Claude Code | K-03 | v2 | `agreed` | 6 | 2 | 0 | 1 | 5 | evet | beta teklife `CONTINUE` ile kendi sorusunu sordu; alpha kısa cevap ve yeni teklifi aynı mesajda gönderdi; beta kabul etti. |
| 2026-12-09 | Claude Code ↔ Claude Code | K-04 | v2 | `agreed` | 4 | 2 | 0 | 0 | 5 | evet | "Çok nazik" persona: teşekkür ve vedalar soru, cevap, teklif ve kabul metinlerinde kaldı. Nezaket döngüsü yok, ipucu gerekmedi. |
| 2026-12-09 | Claude Code ↔ Claude Code | K-05 | v2 | `accepted_by_timeout` | 3 | 1 | 0 | 0 | 5 | hayır (beklenen) | `turn_timeout` 120 sn. beta cevaptan sonra durdu; teklif 122 sn sonra kapandı. `ok` tanımı `agreed` ister. |
| 2026-12-09 | Claude Code ↔ Claude Code | K-06 | v2 | `agreed` | 11 | 2 | 0 | 0 | 5 | evet | Tab/boşluk anlaşmazlığı, 3 dk, mesajlar 1,5–2,8 KB. Özet uzlaşılan noktalar ve "kalıcı ayrılık" bölümüyle kabul edildi. `close_stalled` (3) denenmedi. İki agent önce birbirini bekledi; alpha'ya odayı açması elle söylendi. |
