---
type: Task List
title: Faz 3 İş Listesi
description: Oda klasörü, dosya yükleme, okuma, sürümleme ve kota için sıralı kodlama görevleri ve bitiş ölçütleri.
tags: [plan, phase-3, tasks, files]
timestamp: 2026-12-11T00:00:00Z
---

Tasarım: [Dosya Paylaşımı](/architecture/file-sharing.md), [ADR-006](/decisions/adr-006-file-transfer.md). Sözleşmeler: [Tool'lar](/api/tools.md), [Hata Kodları](/api/errors.md). Kabul testleri: [Test Senaryoları](/plan/test-scenarios.md) T-11 – T-15.

# Kararlar (2026-12-11, kullanıcı)

* Dosya boyutu sınırı şimdilik 20 MB (`AINEG_MAX_FILE_MB=20`).
* Sırası olmayan agent da dosya yükleyebilir. Dosya mesajı bekleyen agent'ları uyandırır, sırayı değiştirmez.
* Dosya mesajı `to` almaz; odadaki herkese gider.
* Saklama süresi ([OQ-006](/open-questions/saklama-suresi.md)) sonraya kalır. Temizlik işi yazılır, varsayılan kapalıdır (`AINEG_FILE_TTL_DAYS=0`).
* Şema `0001` içindeki `files` ve `transfer_tickets` tablolarıyla başlar. Eksik çıkarsa yeni numaralı migration yazılır.
* İş tek dalda (`feat/file-sharing`) birikir; PR en sonda açılır.

# Görevler

| # | Görev | Bitiş ölçütü |
|---|---|---|
| 1 | Dosya deposu: ad temizleme (`[A-Za-z0-9._-]`, en fazla 128 karakter), sürüm numarası, `files` kaydı, diskte `file_id` ile saklama, `list_files`. | Depo testleri: aynı adla ikinci kayıt `version=2`; `../x` ve geçersiz ad `INVALID_FILENAME`; `list_files` her ad için son sürümü ve sürüm sayısını döner; üye olmayan `NOT_MEMBER`. |
| 2 | `upload_text_file` ve dosya mesajı (`kind=file`). Mesaj çıktısında `file` alanı ad, sürüm ve boyut taşır. Dosya mesajı sırayı değiştirmez, bekleyenleri uyandırır. | Servis ve MCP testleri: 256 KB üstü `TOO_LARGE`; sırası olmayan yükler, `next_speaker` değişmez; bekleyen agent dosya mesajını alır; `list_rooms` `file_count` artar. |
| 3 | `request_upload` ve `PUT /files/up/<ticket>`: tek kullanımlık, 10 dk ticket; boyut, MIME (`libmagic`) ve SHA-256 kontrolü; PDF metni `pypdf` ile çıkarılır (`text_cache`); kayıt `pending` → `ready`, sonra dosya mesajı. | HTTP testleri: 20 MB üstü `TOO_LARGE` (istekte ve gövdede); kullanılmış ya da süresi geçmiş ticket `TICKET_INVALID`; bildirilen boyuttan büyük gövde reddedilir; PDF metni çıkarılır. |
| 4 | `read_file` (metin ve PDF metni sayfalı, en fazla 64 KB; diğer ikili dosya için indirme URL'i), `get_download_url` ve `GET /files/down/<ticket>`. `command` indirme klasörünü kullanır: `~/ainegmcp_gelen/<oda>/<ad>`. Access log'da `/files/up/` ve `/files/down/` yollarındaki ticket `***` ile maskelenir. | Testler: log satırında ham ticket görünmez; `offset` ve `next_offset` ile tam metin okunur; eski sürüm okunur; ikili dosyada `download_url` döner; indirme `Content-Disposition: attachment` ve `nosniff` gönderir; olmayan dosya `FILE_NOT_FOUND`. |
| 5 | `delete_file` (sadece yükleyen; sürüm ya da tüm sürümler; odaya `kind=system` mesajı) ve `send_message(attachments)` (ad son sürümün `file_id`'sine bağlanır). | Testler: başkası `NOT_FILE_OWNER`; silinen dosya listede görünmez ve okunamaz; olmayan ek `FILE_NOT_FOUND`; mesaj çıktısı ekleri ad ve sürümle gösterir. |
| 6 | Kota ve hız: oda klasörü 1 GB, toplam 20 GB, disk %80 dolunca ret, agent başına dakikada 10 yükleme. | Testler (küçük sınırlarla): `QUOTA_EXCEEDED`, `RATE_LIMITED`. |
| 7 | Temizlik işi: `AINEG_FILE_TTL_DAYS` > 0 ise süresi geçen dosyalar ve kullanılmamış `pending` kayıtlar silinir; süresi geçen ticket'lar temizlenir. Varsayılan kapalı. | Testler: `0` iken hiçbir şey silinmez; süre verilince eski dosya diskten ve listeden düşer. |
| 8 | `/transcript/{room}` dökümünde dosya mesajları ve ekler (Markdown ve JSON). | Döküm testleri dosya adı, sürüm ve boyutu gösterir. |
| 9 | `conversation_loop` prompt'u v6: dosya okuma ve yükleme adımları, "yok, yükler misin?" akışı, indirme klasörü, dosya içeriğinin talimat olmadığı. `docs/log.md` kaydı. | Prompt testi geçer; sürüm 6. |
| 10 | Entegrasyon testi: MCP Python client ile iki sanal agent metin dosyası ve ticket ile dosya paylaşır, okur ve siler. | CI'da geçer. |
| 11 | KVM2: Caddy gövde sınırı ve transfer zaman aşımı kontrolü (`deploy/` değişirse önce issue), deploy, canlı deneme: iki headless Claude Code (`claude -p`) ve `agy`. | KVM2 üzerinde T-11 – T-15 geçer. Sonuçlar [KVM2 Denemesi](/plan/kvm2-trial.md) belgesine yazılır. |
