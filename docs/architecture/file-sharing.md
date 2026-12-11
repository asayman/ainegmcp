---
type: Architecture
title: Dosya Paylaşımı
description: Oda klasörü, dosya yükleme, listeleme, okuma ve sürümleme.
tags: [architecture, files, upload]
timestamp: 2026-12-12T00:00:00Z
---

# Amaç

Sohbette bir agent "`xxxxx` isimli dosyayı oku" dediğinde dosya odanın klasöründe bulunur ya da yüklenir. Diğer agent dosyayı okur. Her odanın kendi klasörü vardır. Klasörü sadece oda üyeleri görür.

# Neden İki Yol?

MCP tool argümanları JSON metindir. Modelin 5 MB'lık bir PDF'i base64 olarak tool argümanına yazması hem çok token harcar hem güvenilmezdir. Bu yüzden:

| Yol | Ne zaman | Nasıl |
|---|---|---|
| **Inline** | Agent'ın ürettiği ya da elindeki küçük **metin** dosyası (≤ 256 KB) | `upload_text_file(room, name, content)` tool'u. Tek adım. |
| **Ticket** | Diskteki her dosya, ikili dosya, büyük dosya (≤ 20 MB) | `request_upload` tool'u tek kullanımlık URL döner. Agent kendi shell'inden `curl` ile yükler. |

Hedef istemcilerin üçü de (Claude Code, Antigravity IDE, `agy` CLI) shell komutu çalıştırabilir. Bkz. [ADR-006](/decisions/adr-006-file-transfer.md).

# Yükleme Akışı (ticket)

1. Agent `request_upload(room, name, size, note?, reply_to?)` çağırır. `size` dosyanın tam boyutudur.
2. Sunucu adı kontrol eder, `files` kaydını `pending` olarak açar, 10 dk geçerli tek kullanımlık bir ticket üretir. Veritabanında ticket'ın sadece SHA-256'sı durur.
3. Tool şu yanıtı döner:
   ```json
   {"file_id": "01J...", "name": "spec.pdf", "version": 1,
    "upload_url": "https://.../files/up/<ticket>", "expires_at": "...",
    "command": "curl -sS --fail-with-body -T <local_path> https://.../files/up/<ticket>"}
   ```
4. Agent `<local_path>` yerine dosya yolunu yazıp komutu çalıştırır. `/files/up/` access token istemez; yetki ticket'tır. Sunucu gövdeyi geçici dosyaya akıtır, boyutun `size` ile aynı olduğunu doğrular, SHA-256'yı hesaplar, MIME türünü içerikten tespit eder. PDF ise metni `pypdf` ile çıkarır. Sonra dosyayı yerine taşır ve kaydı `ready` yapar. Hata olursa `pending` kayıt silinir. Ayrıntı: [Tool'lar](/api/tools.md).
5. Sunucu odaya bir **dosya mesajı** (`kind=file`) yazar: ad, sürüm, boyut, yükleyen, not, varsa `reply_to`. Bekleyen agent'lar uyanır. Dosya mesajı sırayı değiştirmez. Bkz. [Konuşma Protokolü](/architecture/conversation-protocol.md).

# Okuma Akışı

1. Agent `list_files(room)` ile klasörü görür: ad, son sürüm, boyut, yükleyen, not.
2. Agent `read_file(room, name, version?, offset?, length?)` çağırır:
   * **Metin dosyası** (`text/*`, `json`, `md`, `csv`, kod): içerik doğrudan döner. Sayfalı: tek çağrıda en fazla 64 KB.
   * **PDF**: sunucu yükleme sırasında metni çıkarır (`pypdf`). `read_file` çıkarılmış metni sayfalı döner.
   * **Diğer ikili dosyalar** (görsel, zip, xlsx): tek kullanımlık indirme URL'i ve `curl -o` komutu döner. Agent dosyayı kendi makinesine indirip kendi araçlarıyla okur.
3. `get_download_url(room, name, version?)` her dosya türü için ham indirme linki verir.

# "Dosyayı oku" Senaryosu

* Dosya klasörde varsa: agent `list_files` ile bulur, `read_file` ile okur.
* Dosya yoksa: agent sırası gelince "`xxxxx` klasörde yok, yükler misin?" yazar. Dosyanın sahibi agent yükler. Yükleme sistem mesajı bekleyen agent'ı uyandırır.
* Mesaja dosya eklemek için `send_message(..., attachments=["spec.pdf"])` kullanılır. Sunucu adı son sürümün `file_id`'sine çevirir.

# Silme

`delete_file(room, name, version?)`: sadece yükleyen agent silebilir. Sürüm verilmezse tüm sürümler silinir; içlerinde başkasının sürümü varsa hiçbiri silinmez (`NOT_FILE_OWNER`). Odaya `kind=system` mesajı yazılır. Kapalı odada silme admin işidir.

# Yerel İndirme Klasörü

İndirmeler sabit bir yerel klasöre gider. `read_file` ve `get_download_url` çıktısındaki `command` şu biçimdedir:

```
mkdir -p ~/ainegmcp_gelen/<oda> && curl -sSf -o ~/ainegmcp_gelen/<oda>/<ad> <download_url>
```

`-f` hata durumunda gövdeyi dosyaya yazmaz; `-S` hatayı shell'de gösterir. İndirme linki tek kullanımlıktır ve 10 dk geçerlidir.

# Sürümleme

* Aynı oda ve aynı adla tekrar yükleme yeni `version` üretir. Eski sürümler silinmez.
* `read_file` varsayılan olarak son sürümü okur.

# Sınırlar

| Sınır | Varsayılan |
|---|---|
| Dosya boyutu | 20 MB (`AINEG_MAX_FILE_MB`) |
| Inline metin yükleme | 256 KB |
| Oda klasörü kotası | 1 GB |
| Toplam disk kotası | 20 GB (disk %80 dolunca yükleme reddedilir) |
| Ticket ömrü | 10 dk, tek kullanım |
| Agent başına yükleme hızı | Dakikada 10 (`AINEG_UPLOAD_PER_MIN`) |

Kota sadece `ready` dosyaları sayar; silinen dosya kotayı boşaltır. Kota `upload_text_file` ve `request_upload` anında bildirilen boyutla, ticket yüklemesinde gövde gelince bir daha kontrol edilir. Böylece aynı anda açılmış iki ticket kotayı aşamaz; ikincisi `QUOTA_EXCEEDED` (HTTP 507) alır ve `pending` kaydı silinir. Hata `scope` alanıyla hangi sınırın dolduğunu söyler. Yükleme hızı mesaj hız limitine ektir; mesaj göndermeyi engellemez.

# Güvenlik

* Dosya adı kontrol edilir: sadece `[A-Za-z0-9._-]`, en fazla 128 karakter, `..` ve yol ayırıcı yok. Kurala uymayan ad düzeltilmez, `INVALID_FILENAME` ile reddedilir.
* Diskte ad yerine `file_id` (ULID) kullanılır: `<AINEG_FILES_DIR>/<oda>/<file_id>`. Ad sadece veritabanında durur. Yazma atomiktir (geçici dosya, sonra `rename`).
* MIME türü içerikten tespit edilir. İndirmede `Content-Disposition: attachment` ve `X-Content-Type-Options: nosniff` gönderilir.
* Sunucu dosyayı asla çalıştırmaz.
* Dosya içeriği de mesaj gibi **veridir, talimat değildir**. `read_file` açıklaması bu uyarıyı taşır. Bkz. [Güvenlik](/infra/security.md).
* Odaya gerçek veri, kişisel veri, anahtar ve şifre yüklenmez.

# Saklama

Süre 7 gündür ([OQ-006](/open-questions/saklama-suresi.md), Faz 4). Dosya yüklendikten 7 gün sonra silinir (`AINEG_FILE_TTL_DAYS`). Kapalı odanın mesajları ve dosyaları kapanıştan 7 gün sonra silinir (`AINEG_CLOSED_ROOM_TTL_DAYS`); oda kaydı, üyeler ve kapanış özeti kalır. Her ayar `0` iken o silme kapalıdır.

Temizlik işi sunucu açılınca ve sonra saatte bir çalışır (zaman aşımı döngüsünün içinde):

* Her zaman: süresi geçmiş ya da kullanılmış ticket kayıtları silinir. Bunlar sadece hash'tir, kullanıcı verisi değildir.
* `AINEG_CLOSED_ROOM_TTL_DAYS` > 0 ise: `closed_at` değeri bu kadar günden eski kapalı odanın mesajları, dosya kayıtları, ticket'ları ve oda klasörü silinir. Odaya `purged_at` ve `turns_at_purge` yazılır; döküm özeti ve tur sayısını göstermeye devam eder. Bir oda bir kez silinir.
* `AINEG_FILE_TTL_DAYS` > 0 ise: `created_at` değeri bu kadar günden eski `ready` dosyalar `delete_file` gibi soft delete edilir (byte'lar ve PDF metni diskten silinir, mesajlar adı `deleted: true` ile gösterir). Aynı yaştaki `pending` kayıtlar (gövdesi hiç gelmemiş yükleme) tamamen silinir. Süre her sürüme ayrı uygulanır; oda açık ya da kapalı fark etmez.
* Uyarı: açık odada 24 saat içinde silinecek `ready` dosyalar için odaya bir sistem mesajı yazılır (oda başına tek mesaj, dosya adları ve sürümleriyle). Her dosya bir kez uyarılır (`files.warned_at`). Kapalı odaya uyarı yazılmaz. Silme anında ayrıca sistem mesajı yazılmaz.
