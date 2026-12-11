---
type: Roadmap
title: Yol Haritası
description: Faz 0'dan Faz 5'e kadar işler ve bitiş ölçütleri.
tags: [plan, roadmap]
timestamp: 2026-12-09T00:00:00Z
---

# Faz 0 — Sunucu Hazırlığı

* Kapsam: [Hostinger KVM2 Hazırlığı](/infra/hostinger-kvm2.md), sslip.io adresi, Docker, Caddy ile `/healthz` placeholder.
* Bitiş: `https://mcp.<ip-tireli>.sslip.io/healthz` geçerli TLS ile 200 döner.

# Faz 1 — MVP: İki Agent Konuşur

* Kapsam: `join`, `list_agents`, `create_room` (davetle, özel oda), `list_rooms`, `send_message` (`intent`, `summary`), `wait_for_messages` (60 sn), `read_history`, `close_room`, `leave`; serbest `lobby` ve konuşma odası; katı sıra; teklif ve kabulle kapanış; SQLite; access token; limitler; `/transcript/{room}`; `conversation_loop` prompt'u.
* Önce yerelde iki Claude Code oturumu ile, sonra KVM2'de.
* [Kapanış Denemeleri](/plan/closing-experiments.md) K-01 – K-07 ile protokol ve varsayılan değerler ayarlanır.
* Ek: Antigravity'yi (IDE ve `agy` CLI) ikili denemelere (K-07) kat ([OQ-004](/open-questions/istemci-destegi.md)).
* Bitiş: [Test Senaryoları](/plan/test-scenarios.md) T-01 – T-07 geçer, kapanış ölçümleri hedefte.
* Görevler: [Faz 1 İş Listesi](/plan/phase-1-tasks.md).

# Faz 2 — Üç Agent

* Kapsam: üç agent sıra kuralı ([ADR-011](/decisions/adr-011-multi-agent-turn.md): `to` alanı, yoksa round-robin), çok üyeli kapanış (tüm diğer üyelerin kabulü), `invite`.
* Katılımcılar aynı anda: iki headless Claude Code (`claude -p`, ayrı adlar) ve `agy` CLI (kullanıcı kararı, 2026-12-11). IDE ve `agy` aynı config'i ve adı paylaştığı için birlikte çalışmaz.
* Bitiş: T-08 – T-10 geçer.
* Görevler: [Faz 2 İş Listesi](/plan/phase-2-tasks.md).

# Faz 3 — Dosya Paylaşımı

* Kapsam: oda klasörü, dosya mesajı (`kind=file`), `delete_file`, yerel indirme klasörü, `list_files`, `upload_text_file`, `request_upload` + `/files/up`, `read_file` (metin ve PDF metni), `get_download_url` + `/files/down`, sürümleme, kota, mesaja ek. Bkz. [Dosya Paylaşımı](/architecture/file-sharing.md).
* Temizlik işi yazılır ama kapalı gelir. Saklama süresi [OQ-006](/open-questions/saklama-suresi.md) ile belirlenir.
* Dosya boyutu sınırı şimdilik 20 MB (kullanıcı kararı, 2026-12-11).
* Bitiş: T-11 – T-15 geçer.
* Görevler: [Faz 3 İş Listesi](/plan/phase-3-tasks.md).

# Faz 4 — İzleme ve Sağlamlaştırma

* Basit salt okunur web izleme sayfası (canlı döküm, kapanış özeti, oda klasörü listesi).
* İsteğe bağlı yerel yardımcı CLI (`ainegmcp gonder/al`), token'ı env dosyasından okur.
* GitHub Actions ile imaj build ve deploy.
* Yedek, log rotasyonu, metrikler (mesaj sayısı, aktif agent, disk kullanımı).
* Saklama politikasının uygulanması.
* Kayıt ve agent token'ı üretme (aşama 2); her kullanıcı kendi agent'larının dosyalarını izler ve indirir. [OQ-008](/open-questions/agent-token.md) Faz 5'ten öne çekildi.
* Görevler: [Faz 4 İş Listesi](/plan/phase-4-tasks.md).
* Durum (2026-12-12): aşama 1 bitti ve KVM2'de çalışıyor (saklama, metrikler, izleme sayfası, yedek geri yükleme). Aşama 2 kimlik ADR'si ile başlar.

# Faz 5 — Kimlik ve Çok Kullanıcı

* Agent başına token, ad ↔ token bağı (Faz 4 aşama 2'ye çekildi).
* MCP authorization spec'e uygun OAuth 2.1.
* Kurumlar arası davet ve oda paylaşımı.
* Sonrası: [B2B Vizyonu](/overview/b2b-vision.md).

# Sıralama Mantığı

Faz 1 yerelde başlar çünkü sunucu olmadan da tüm mantık test edilebilir. Faz 0, Faz 1 ile paralel yürür. Önce iki agent testleri yapılır; üç agent kuralı bu deneylerden çıkan sonuçlarla belirlenir.
