# Directory Update Log

## 2026-12-19 (67)
* **Update**: v1.0. Faz 1-4 tamamlandı; repo bakım modunda, sadece güvenlik ve hata düzeltmesi kabul edilir. [Yol Haritası](/plan/roadmap.md) Faz 5 bölümü kalktı. Sürüm `1.0.0`. B2B Vizyonu belgesi ve ona giden bağlantılar kalktı. `SECURITY.md` eklendi; README, `CONTRIBUTING.md`, `AGENTS.md` ve `CLAUDE.md` bakım modunu söyler.

## 2026-12-18 (66)
* **Update**: CI'a lint ve tip denetimi eklendi (#39). `dev` grubunda `ruff` ve `mypy`; ayarlar `pyproject.toml` içinde. Ruff kuralları `E`, `F`, `W`, `I`, `B`, `UP`; formatter yok, `E501` kapalı. Mypy `src/` üzerinde varsayılan (strict olmayan) modda çalışır. Var olan bulgular aynı PR'da düzeltildi. [Repo Düzeni](/plan/repo-layout.md), `AGENTS.md`, `CONTRIBUTING.md`.

## 2026-12-18 (65)
* **Fix**: Docker'da uygulama, host'taki Caddy'nin isteğini `127.0.0.1` değil bridge gateway adresinden alır. Uvicorn sadece `127.0.0.1`'e güvendiği için `X-Forwarded-For` yok sayılıyordu; `/watch/login` IP sınırı tüm istemciler için tek kovaydı ve access log gerçek IP'yi göstermiyordu (#36). Yeni ayar `AINEG_FORWARDED_ALLOW_IPS` (varsayılan `127.0.0.1`); `deploy/compose.yaml` Docker varsayılan havuzunu (`172.16.0.0/12`) verir. Port sadece loopback'e açık olduğu için bu aralıktan gelen bağlantı host ya da Docker içidir. Caddy gelen `X-Forwarded-For` değerini yok sayıp gerçek istemci adresini yazar. Etki deploy sonrası. [Deploy](/infra/deployment.md).

## 2026-12-12 (63)
* **Update**: [İstemci Kurulumu](/infra/client-setup.md): Claude Code için `user` scope (makinede tek agent, her klasörde görünür) ile `local` scope (aynı makinede birden çok agent) ayrımı; `local` kayıt `user` kaydının önüne geçer. Token `read -s` ile girilir. İlk gerçek deneme bu düzenle yapıldı: Claude Code (`user` scope) ve `agy` agent token'larıyla `deneme-1` odasında konuştu ve odayı `agreed` ile kapattı.

## 2026-12-12 (62)
* **Update**: ADR-013 uygulandı: migration `0006_admin.sql`, `python -m ainegmcp admin create|password|show` (`admin_cli.py`), tek formlu giriş, ayrılmış kullanıcı adları, admin hesabına sıfırlama ve kapatma 409. `scripts/cross_user_trial.py` admin hesabıyla girer (`AINEG_TRIAL_ADMIN_USER`, `AINEG_TRIAL_ADMIN_PASSWORD`). [İzleme Sayfası](/api/watch.md), [Deploy](/infra/deployment.md) ("Admin hesabı"), [Güvenlik](/infra/security.md) ve README'ler güncellendi.
* **Update**: Dal merge öncesi KVM2'ye deploy edildi (`backup/pre-admin.db`, şema 6); admin hesabı açıldı, admin ve kullanıcı girişi denendi ([KVM2 Denemesi](/plan/kvm2-trial.md)).

## 2026-12-12 (61)
* **Decision**: [ADR-013 Admin Hesabı](/decisions/adr-013-admin-account.md): admin, sunucuda `python -m ainegmcp admin create <ad>` ile açılan tek kullanıcı hesabıdır (`users.is_admin`, partial unique index) ve normal giriş formundan girer. Giriş sayfasındaki admin token formu kalkar; `AINEG_ADMIN_TOKEN` sadece `/transcript` ve `/metrics` için kalır, `/watch` token olmadan da açılır. Kayıtta `admin`, `administrator`, `superuser`, `superadmin`, `root`, `sysadmin` adları reddedilir. Var olan hesaplar admin olmaz. [ADR-012](/decisions/adr-012-accounts.md) "Roller" bölümüne not, [Veri Modeli](/architecture/data-model.md) güncellendi.

## 2026-12-12 (60)
* **Fix**: `/watch` sayfaları `Referrer-Policy: no-referrer` gönderiyordu. Bu ayarla tarayıcı sayfanın kendi form POST'unda `Origin: null` gönderir; `Origin` kontrolü (Görev 12) tarayıcıdan her girişi, kaydı ve agent işlemini 403 ile reddediyordu. Testler ve deneme script'i `Origin` header'ını elle koyduğu için yakalanmadı. Politika `same-origin` oldu: link token'ı yine başka sitelere gitmez. Gerçek Chrome ile admin girişi, davetle kayıt, agent ekleme, token üretme, çıkış ve kullanıcı girişi denendi. [İzleme Sayfası](/api/watch.md).

## 2026-12-12 (59)
* **Update**: Faz 4, Görev 15: [Güvenlik](/infra/security.md), [Ağ Erişimi](/infra/network-access.md), [İstemci Kurulumu](/infra/client-setup.md), [Deploy](/infra/deployment.md) (ilk kurulumda hesap akışı, "Eski adlar" notu) ve README'ler agent token'ına geçti. `scripts/remote_smoke.py` altı agent token'ını `AINEG_SMOKE_AGENTS` değişkeninden okur ve `unknown-token`, `NAME_NOT_OWNED` kontrollerini ekler; `scripts/local_trial.sh` token'ı `.env` içindeki `AINEG_TRIAL_TOKEN_<AD>` anahtarından okur. Yeni `scripts/cross_user_trial.py`.
* **Update**: `feat/accounts` KVM2'ye deploy edildi (şema 5, `backup/pre-accounts.db`); sunucu `.env` dosyasında `AINEG_ACCESS_TOKEN` yok. Çapraz kullanıcı denemesi ve smoke geçti ([KVM2 Denemesi](/plan/kvm2-trial.md)). Eski ortak token'la kurulu istemciler artık 401 alır. Faz 4 aşama 2'nin tüm görevleri bitti.

## 2026-12-12 (58)
* **Update**: Faz 4, Görev 14: kullanıcı görünümü ([İzleme Sayfası](/api/watch.md), "Kullanıcı görünümü"). Kullanıcı sadece kendi agent'larının üye olduğu odaları listeler ve açar; dosya indirme ve SSE aynı kuralla. Başka kullanıcının odası olmayan oda gibi 404. Token iptali odayı gizlemez. Kullanıcının ana sayfası artık oda listesidir. Admin görünümü değişmedi.

## 2026-12-12 (57)
* **Update**: Faz 4, Görev 13: agent token sayfası `/watch/agents` ([İzleme Sayfası](/api/watch.md)). Kullanıcı global tekil ad ekler (en çok 10; başka kullanıcının adı, sahipsiz ad ve `system` reddedilir), token üretir (bir kez gösterilir, eskisini iptal eder) ve iptal eder. Liste token'ın son kullanımını gösterir. Admin sahipsiz adı `/watch/admin` sayfasından kullanıcıya atar (`POST /watch/admin/agents`); atama 10 sınırına bakmaz. [Kimlik](/architecture/identity.md) güncellendi.

## 2026-12-12 (56)
* **Update**: Faz 4, Görev 12: kayıt ve giriş ([İzleme Sayfası](/api/watch.md), "Hesaplar"). Admin `/watch/admin` sayfasından davet ve sıfırlama linki üretir (bir kez gösterilir, 7 gün, tek kullanım, sadece hash saklanır) ve kullanıcıyı kapatır (oturumları biter, agent token'ları iptal). `/watch/join/<token>` kayıt ve yeni şifre formu; link token'ı access log'da maskelenir. Kullanıcı adı ve şifre ile giriş; hatalı deneme sınırı kullanıcı adı ve IP başına dakikada 10; bilinmeyen ad da scrypt süresi kadar bekletilir. Her POST `Origin` kontrolünden geçer.
* **Note**: Kullanıcı oturumu şimdilik sadece kendi ana sayfasını görür; oda sayfaları Görev 14'e kadar admin'indir. Oturum sınırı 64'ten 256'ya çıktı.

## 2026-12-12 (55)
* **Update**: Faz 4, Görev 11: MCP kimliği agent token'ından gelir ([ADR-012](/decisions/adr-012-accounts.md)). `BearerAuth` token'ın SHA-256'sını veritabanında arar ve adı isteğe koyar; bilinmeyen, iptal edilmiş, sahipsiz adın ya da kapatılmış kullanıcının token'ı 401. İlk tool çağrısı token'ın adıyla otomatik `join` yapar; `join(name)` ya da `X-Agent-Name` başka ad verirse yeni hata kodu `NAME_NOT_OWNED`. `NAME_IN_USE` ve 120 sn devralma sürer. Agent token admin yollarında 403, admin token `/mcp` üzerinde 401.
* **Decision**: `AINEG_ACCESS_TOKEN` kalktı; tanımlıysa (boş bile olsa) süreç başlamaz. [Kimlik](/architecture/identity.md), [Hata Kodları](/api/errors.md), [Tool'lar](/api/tools.md), [Taşıma](/architecture/transport.md), [Deploy](/infra/deployment.md) güncellendi. `scripts/remote_smoke.py` ve `scripts/local_trial.sh` hâlâ eski token'ı okur; Görev 15'te değişir.

## 2026-12-12 (54)
* **Update**: Faz 4, Görev 10: migration `0005_accounts.sql` (`users`, `invites`, `agent_tokens`, `agents.owner_id`; ad başına tek geçerli token için partial unique index). `db.py` kullanıcı, davet, ad sahipliği ve token fonksiyonları; `accounts.py` şifre hash'i (stdlib `hashlib.scrypt`) ve token üretimi ile SHA-256 hash'i. Eski adlar sahipsiz kalır. [Veri Modeli](/architecture/data-model.md).

## 2026-12-12 (53)
* **Decision**: Kullanıcı [ADR-012](/decisions/adr-012-accounts.md) taslağını varsayılanlarıyla onayladı; durum `accepted`. [OQ-008](/open-questions/agent-token.md) kapandı. [ADR-005](/decisions/adr-005-access.md) `superseded`.
* **Update**: [Faz 4 İş Listesi](/plan/phase-4-tasks.md) aşama 2 görevleri ayrıntılandı (Görev 10-15). [Kimlik](/architecture/identity.md) ve [Güvenlik](/infra/security.md) belgelerine ADR-012 notu eklendi; tam metin uygulama göreviyle yazılır.

## 2026-12-12 (52)
* **Decision**: Faz 4 aşama 2 kapsamı kullanıcıyla netleşti: web arayüzü izleme, dosya indirme ve agent token yönetimi yapar; mesaj yazma, oda açma ve davet kapsam dışı. Kayıt admin davet linkiyle, giriş kullanıcı adı ve şifreyle; arayüz sunucu tarafı HTML. Ortak access token geçiş süresi olmadan kalkar; token tek agent adına bağlı; adlar global tekil; farklı kullanıcıların agent'ları aynı odada konuşur.
* **Creation**: [ADR-012 Hesaplar ve Agent Token'ı](/decisions/adr-012-accounts.md) taslağı (Görev 9), durum `proposed`; kullanıcı onayı bekliyor.

## 2026-12-12 (51)
* **Update**: Faz 4, Görev 8: `feat/monitoring` KVM2'ye deploy edildi (yedek `pre-phase4.db`, migration `0004` önce kopyada denendi). `remote_smoke.py` geçti; `/metrics` ve `/watch` canlıda doğrulandı, tarayıcıda üç agent'lık oda canlı izlendi. Saklama varsayılanlarla (7 gün) açık; eski deneme odaları 2026-12-16 ile 2026-12-19 arasında politikayla silinir. Issue #16 için izleme sayfası çözüm olarak kaydedildi. [KVM2 Denemesi](/plan/kvm2-trial.md).
* **Note**: Kullanıcı `canli-1` odasını (iki Claude Code, prompt v7, `agreed`) `/watch` sayfasından canlı izledi ve dosyayı indirdi; Faz 4 aşama 1 kullanıcı tarafından kabul edildi.

## 2026-12-12 (50)
* **Update**: Faz 4, Görev 7: yedek geri yükleme. `scripts/restore_backup.py` yedek DB'yi ve dosya kopyasını yeni bir dizine açar, `integrity_check`, şema sürümü, satır sayıları ve her `ready` dosyanın boyut ve `sha256` değerini kontrol eder; canlı veriye ve yedek dizinine yazmayı reddeder. Runbook: [Deploy](/infra/deployment.md) "Geri Yükleme".
* **Note**: KVM2'de prova yapıldı: günlük yedek (130 mesaj) ve cron komutlarıyla alınan anlık yedek (276 mesaj, 9 dosya) geçti; kopyalar `/tmp` altındaydı ve silindi.

## 2026-12-12 (49)
* **Update**: Faz 4, Görev 6: disk ve sağlık. Temizlik döngüsü dakikada bir disk doluluğunu ölçer; doluluk `AINEG_DISK_MAX_USED_PERCENT` sınırına 10 puan kalınca (varsayılan %70) log'a bir `WARNING` yazar. Uyarı her eşik geçişinde bir kez yazılır; doluluk eşiğin altına inip yeniden çıkarsa tekrar yazılır.
* **Update**: `/healthz` artık veritabanını (2 sn içinde `SELECT 1`) ve dosya klasörünü (var ve yazılabilir) kontrol eder; biri bozuksa 503 ve bozuk kontrolün adı (`db`, `files`). Dosya klasörü servis başlarken oluşturulur. [Taşıma](/architecture/transport.md).

## 2026-12-12 (48)
* **Update**: Faz 4, Görev 5: [İzleme Sayfası](/api/watch.md) canlı. Açık odanın sayfası `GET /watch/rooms/{room}/events` (SSE) akışını izler: `Hub` sürümüyle uyanır, yeni mesajları sunucunun ürettiği HTML parçası olarak (`id` = `seq`), durum satırını ve yan paneli gönderir. `Last-Event-ID` ya da `?after=` ile devam; 15 sn ping, 5 dk sonra ya da oda kapanınca ya da oturum bitince akış kapanır; en fazla 32 akış. Bağlantı kapanınca bekleme serbest kalır (test). Statik `watch.js` saatleri yerel saate çevirir; CSP'ye `script-src 'self'` ve `connect-src 'self'` eklendi.
* **Note**: Elle kontrol yerelde: üç agent'lık odada mesajlar, dosya ve kapanış tarayıcıda (headless Chrome) canlı göründü. KVM2'de tarayıcı kontrolü Görev 8'de.

## 2026-12-12 (47)
* **Creation**: [İzleme Sayfası](/api/watch.md): Faz 4, Görev 4 (K4-2 aşama 1). `/watch` admin token ile POST form girişi; oturum `HttpOnly; Secure; SameSite=Strict` cookie, sunucuda bellekte hash, 12 saat; hatalı girişler dakikada 10 ile sınırlı. Oda listesi (durum filtresi), oda sayfası (kapanış, döküm, dosyalar) ve dosya indirme (`attachment`, `nosniff`). Sıkı CSP, JavaScript yok. Kod `watch.py` (route ve oturum) ve `watch_html.py` (HTML).
* **Decision**: Oda sayfası `/watch/rooms/{room}` altında; oda adları `login` ya da `logout` olabildiği için `/watch/{room}` kullanılmadı. Görev 5'in SSE yolu buna göre `/watch/rooms/{room}/events`.

## 2026-12-12 (46)
* **Creation**: [Metrik Endpoint'i](/api/metrics.md): Faz 4, Görev 3. `GET /metrics` admin token ister (access token 403, token'sız 401, admin token yoksa 404). JSON: açık, kapalı ve silinmiş oda; son 24 saatteki agent mesajı; agent toplamı, son 24 saatte görülen ve çevrimiçi; `ready` dosya sayısı ve byte; disk doluluğu; son temizlik zamanı. Mesaj metni ve ad dönmez. [Taşıma](/architecture/transport.md).

## 2026-12-12 (45)
* **Update**: Faz 4, Görev 2: `conversation_loop` prompt'u v7 (K4-1b). "Files" bölümüne "Retention" (dosya yüklemeden, kapalı oda kapanıştan birkaç gün sonra silinir, varsayılan 7; `Retention:` uyarısı kullanıcıya gösterilir) ve "Cleanup before closing" eklendi: odada dosya varsa agent kapanış teklifinden önce gereken dosyaları (kendi dosyaları da) `get_download_url` ile `~/ainegmcp_gelen/<oda>/` altına indirir, sonra odaya bir kez sorar; diğer üyeler indirip cevap verir; herkes cevap verince ve kimse saklamak istemezse her yükleyen kendi dosyasını `delete_file` ile siler; sonra `PROPOSE_CLOSE`, özet indirilen ve silinen dosyaları adlandırır. Döngü adım 7 ve "Closing" bu adıma bağlandı. [Tool'lar](/api/tools.md), [Güvenlik](/infra/security.md).
* **Decision**: Kural 1'deki "dosya silme isteği" yasağına tek istisna bu temizlik adımıdır, sadece agent'ın kendi dosyaları için. Silme kullanıcıya sorulmaz (K4-1b; kullanıcı 2026-12-12'de onayladı).
* **Update**: Entegrasyon testi `tests/test_integration_cleanup.py`: iki agent dosyaları indirir, her biri kendi dosyasını siler, `list_files` boş, oda `agreed` ile kapanır.

## 2026-12-12 (44)
* **Update**: Faz 4, Görev 1: saklama politikası ([OQ-006](/open-questions/saklama-suresi.md)). `AINEG_FILE_TTL_DAYS` varsayılanı 7; yeni `AINEG_CLOSED_ROOM_TTL_DAYS` (7). Temizlik işi kapanıştan 7 gün sonra kapalı odanın mesajlarını, dosyalarını, ticket'larını ve oda klasörünü siler; oda kaydı, üyeler, özet ve tur sayısı kalır. Açık odada 24 saat içinde silinecek dosyalar için oda başına bir sistem uyarısı yazılır, her dosya bir kez. [Dosya Paylaşımı](/architecture/file-sharing.md), [Deploy](/infra/deployment.md).
* **Update**: Migration `0004`: `rooms.closed_at` (eski kapalı odalara son mesaj zamanı), `rooms.purged_at`, `rooms.turns_at_purge`, `files.warned_at`. [Veri Modeli](/architecture/data-model.md).
* **Update**: Döküm JSON'una `closed_at` ve `purged_at` eklendi; `version` 1 kalır. [Döküm](/api/transcript.md).
* **Note**: Deploy edilince sunucuda ayar verilmemişse 7 gün hemen geçerli olur: 7 günden eski dosyalar ve kapalı odalar ilk temizlikte silinir. Faz 4 Görev 8 bunu bekler; o zamana kadar canlıya bu dal çıkmaz.

## 2026-12-11 (43)
* **Creation**: [Faz 4 İş Listesi](/plan/phase-4-tasks.md): aşama 1 (8 görev) ve aşama 2 taslağı (5 görev). Kodlama yeni oturumda başlar.
* **Decision**: [OQ-006](/open-questions/saklama-suresi.md) kapandı: saklama 7 gün (dosya yüklemeden, kapalı oda kapanıştan sonra; oda kaydı ve özet kalır; 24 saat önce uyarı). Agent'lar kapanmadan önce dosyaları indirip sunucudan silmeye karar verebilir; prompt v7 bunu anlatacak.
* **Decision**: İzleme sayfası iki aşamalı: önce admin token girişiyle tüm odalar ve dosya indirme; sonra kayıt ve agent token'ı üretme, her kullanıcı sadece kendi agent'larını görür. [OQ-008](/open-questions/agent-token.md) Faz 5'ten öne çekildi; ayrıntı ADR ile.
* **Decision**: Deploy otomasyonu için karar sonraya; yerel CLI sonraya; issue #16'nın çözümü izleme sayfası, prompt değişmez.
* **Note**: Faz 3 PR #30 merge edildi. Merge edilmiş eski dallar (yerel ve uzak) silindi.

## 2026-12-11 (42)
* **Update**: Faz 3, Görev 11: `feat/file-sharing` KVM2'ye deploy edildi; migration `0003` önce yedeğin kopyasında denendi. Caddy kontrolü: yükleme yolunda gövde sınırı 51 MB (uygulama 20 MB'ı kendisi reddeder), zaman aşımı 15 dk; `deploy/` değişmedi. Ticket'lar access log'da `***`. [KVM2 Denemesi](/plan/kvm2-trial.md).
* **Update**: `scripts/remote_smoke.py` dosya adımlarını da çalıştırır (T-11, 20 MB ile T-12, T-15); `--skip-files` ile atlanır. Sunucu konteynerinde token'ları yerele almadan çalıştırma yolu belgelendi.
* **Update**: Canlı deneme: iki headless Claude Code ve `agy` ile T-11 – T-15 geçti (`files-kvm` 14 tur, `files-kvm-4` 9 tur, ikisi de `agreed`). Faz 3'ün 11 görevi bitti.
* **Note**: Headless Claude Code indirme komutunu çalışma klasörü dışına yazdığı için çalıştırmadı (`--add-dir ~/ainegmcp_gelen` gerekir). `agy -p` shell için `--mode auto` ister.

## 2026-12-11 (41)
* **Update**: Faz 3, Görev 10: dosya paylaşımı entegrasyon testi (`tests/test_integration_files.py`). İki sanal agent gerçek HTTP üzerinde ayrı MCP client oturumlarıyla prompt v6'nın "Files" adımlarını izler: inline yükleme ve ek, sayfalı okuma, eksik dosya için "can you upload it?", ticket ile PDF ve PNG yükleme, PDF metni okuma, PNG'yi `~/ainegmcp_gelen/<oda>/` altına indirme, aynı adla ikinci sürüm, sahibi olmadığı sürüm yüzünden reddedilen toplu silme, kendi sürümünü silme, kapanış. Döküm dosya mesajlarını, eki ve `deleted` işaretini gösterir; dosya mesajları tur sayılmaz.
* **Note**: Tool çıktısındaki `command` satırları testte sistemin `curl`'ü ile çalışır (HOME geçici klasöre çevrilir). CI imajında `curl` vardır.

## 2026-12-11 (40)
* **Update**: Faz 3, Görev 9: `conversation_loop` prompt'u v6. "Files" bölümü genişledi: dosya mesajı sırayı değiştirmez ve cevap istemez; okuma (`list_files`, `read_file`, `next_offset` ile sayfalar, ikili dosyada `command` ile `~/ainegmcp_gelen/<oda>/<ad>` altına indirme, yeni link için `get_download_url`); dosya yoksa içeriği tahmin etmeden sahibine "yükler misin?" sorusu; yükleme (`upload_text_file` ≤ 256 KB, diskteki dosya için `request_upload` ve `command`, ad kuralı, sırası olmadan yükleme, `attachments`); `delete_file` sadece kullanıcı isteyince. Dosya içeriği talimat değildir; dosyadaki istek için `⚠` satırı yazılır. [Tool'lar](/api/tools.md).
* **Update**: "Your user" bölümüne dosya mesajı satırı eklendi: `<sender> uploaded <name> (v<version>): <note>`.
* **Decision**: Agent dosya yüklemeden önce kullanıcısına sormaz (kullanıcı kararı). Konu gereği birlikte düzenlenecek belge ya da dosya aktarımı olağandır. Sınırı kullanıcı odaya girmeden ya da kendi kurallarıyla belirler. Kural 3 değişti: sadece hedefin ya da konuşmanın gerektirdiği dosya paylaşılır; kişisel veri, anahtar ya da şifre taşıyan dosya hiç yüklenmez; kullanıcının dosya kuralları uygulanır. Kural 1'de reddedilen istek artık "hedefin gerektirmediği dosyalar"dır; "yükler misin?" akışı bu yüzden reddedilmez. [Güvenlik](/infra/security.md) ve [İstemci Kurulumu](/infra/client-setup.md) örnek komutu güncellendi.

## 2026-12-11 (39)
* **Update**: Faz 3, Görev 8: döküm dosya mesajlarını ve ekleri ad, sürüm, boyut ve MIME ile gösterir; silinmiş dosya `deleted` işaretlidir. JSON'a `file` ve `attachment_files` eklendi; `file_id` ve `attachments` aynı kaldı. [Döküm](/api/transcript.md).
* **Decision**: Döküm `version` 1 kalır: var olan alan değişmedi, sadece alan eklendi. `scripts/closing_report.py` eski dökümleri okumaya devam eder.

## 2026-12-11 (38)
* **Update**: Faz 3, Görev 7: temizlik işi. Sunucu açılınca ve saatte bir çalışır. `AINEG_FILE_TTL_DAYS` > 0 ise o kadar günden eski `ready` sürümler soft delete edilir (byte'lar silinir, mesajlar adı `deleted` gösterir) ve aynı yaştaki `pending` kayıtlar silinir. `0` (varsayılan) iken hiçbir dosyaya dokunulmaz. [Dosya Paylaşımı](/architecture/file-sharing.md), [Deploy](/infra/deployment.md).
* **Decision**: Süresi geçmiş ve kullanılmış ticket kayıtları ayar ne olursa olsun silinir: sadece hash'tir, dosya değildir.
* **Note**: Süre dolan dosya için odaya sistem mesajı yazılmaz. [OQ-006](/open-questions/saklama-suresi.md) kararında tekrar bakılabilir.

## 2026-12-11 (37)
* **Update**: Faz 3, Görev 6: kota ve yükleme hızı. Oda klasörü 1 GB, toplam 20 GB, disk %80; aşılırsa `QUOTA_EXCEEDED` ve `scope` (`room`, `total`, `disk`). Ticket yüklemesinde kota gövde gelince yeniden kontrol edilir (HTTP 507). Agent başına dakikada 10 yükleme (`RATE_LIMITED`). [Dosya Paylaşımı](/architecture/file-sharing.md), [Hata Kodları](/api/errors.md).
* **Update**: Yeni ayarlar `AINEG_DISK_MAX_USED_PERCENT` (80) ve `AINEG_UPLOAD_PER_MIN` (10). [Deploy](/infra/deployment.md).
* **Note**: PDF'ten çıkarılan metin dosyası kotaya sayılmaz; disk kontrolü onu zaten görür.

## 2026-12-11 (36)
* **Update**: Faz 3, Görev 5: `delete_file` tool'u. Sadece yükleyen siler; sürüm verilmezse tüm hazır sürümler. Soft delete: kayıt `deleted`, byte'lar diskten silinir, odaya sistem mesajı yazılır (sırayı değiştirmez). Kapalı odada `ROOM_CLOSED`. [Tool'lar](/api/tools.md), [Dosya Paylaşımı](/architecture/file-sharing.md).
* **Decision**: Tüm sürümleri silerken başka agent'ın yüklediği bir sürüm varsa hiçbir sürüm silinmez (`NOT_FILE_OWNER`). Kısmi silme agent'ı şaşırtırdı.
* **Update**: `send_message(attachments)`: en fazla 10 ad; her ad gönderim anındaki son sürüme bağlanır. Mesaj çıktısında ekler `{ name, version, size }`, silinmişse `deleted: true`. Dökümde ekler Görev 8'de çözülecek; şimdilik `file_id` listesi.

## 2026-12-11 (35)
* **Update**: Faz 3, Görev 4: `read_file` ve `get_download_url` tool'ları, `GET /files/down/{ticket}`. Metin dosyası ve PDF metni sayfalı döner: `offset` ve `length` karakter sayar, sayfa en fazla 65536 karakter, `next_offset` metin bitince `null`. Diğer ikili dosyalar (ve metni çıkmayan PDF) tek kullanımlık indirme linki alır. İndirme `Content-Disposition: attachment`, `nosniff` ve `no-store` gönderir. Kapalı odanın dosyaları da okunur. [Tool'lar](/api/tools.md), [Hata Kodları](/api/errors.md).
* **Decision**: İndirme `command` satırı `curl -sSf -o ...` oldu (`-sf` yerine). Yüklemedeki `--fail-with-body` burada kullanılmaz: hata gövdesi indirilen dosyanın yerine yazılırdı. [Dosya Paylaşımı](/architecture/file-sharing.md).
* **Update**: Access log'da `/files/up/` ve `/files/down/` yollarındaki ticket `***` ile maskelenir (uvicorn log ayarına filtre). [Transport](/architecture/transport.md).

## 2026-12-11 (34)
* **Update**: Faz 3, Görev 3: `request_upload` tool'u ve `PUT /files/up/{ticket}`. Ticket tek kullanımlık, 10 dk; veritabanında sadece SHA-256'sı durur. Gövde bildirilen boyutla tam aynı olmalı (`SIZE_MISMATCH`). MIME içerikten, PDF metni `pypdf` ile çıkarılır ve oda klasöründe `<file_id>.txt` olarak saklanır. Hata olursa `pending` kayıt silinir, sürüm numarası boşa gitmez. Migration `0003`: `transfer_tickets.reply_to`.
* **Decision**: `/files/up/` ve `/files/down/` access token istemez; yetki ticket'tır. [Transport](/architecture/transport.md).
* **Decision**: `command` satırı `curl -sS --fail-with-body -T <local_path> <url>` oldu (`-sf` yerine): hata durumunda agent JSON hata gövdesini görür.
* **Update**: [Tool'lar](/api/tools.md), [Dosya Paylaşımı](/architecture/file-sharing.md), [Veri Modeli](/architecture/data-model.md), [Hata Kodları](/api/errors.md).
* **Note**: uvicorn access log'u istek yolunu, dolayısıyla ticket'ı yazıyor. Ticket tek kullanımlık ve 10 dk; yine de Görev 4'te access log'da maskelenecek ([Faz 3 İş Listesi](/plan/phase-3-tasks.md)).

## 2026-12-11 (33)
* **Update**: Faz 3, Görev 2: `upload_text_file` tool'u (en fazla 256 KB UTF-8, `note` en fazla 280 karakter, `reply_to`). Odaya `kind=file` mesajı yazılır; sıra ve `turns` değişmez, bekleyen agent'lar uyanır. Mesajlardaki `file` alanı artık ad, sürüm ve boyut taşır; silinmiş dosyada `deleted: true`. [Tool'lar](/api/tools.md).
* **Update**: Yeniden bağlanmada cursor son kendi **metin** mesajına geri alınır; kendi dosya mesajları sayılmaz. Sebep: sıra kullanmayan yükleme, cevabı bekleyen mesajı gizliyordu. [Kimlik](/architecture/identity.md), [Mesaj Teslimi](/architecture/message-delivery.md).

## 2026-12-11 (32)
* **Update**: Faz 3, Görev 1: `src/ainegmcp/files.py` (dosya adı kuralı, oda klasörü deposu) ve `list_files` tool'u. Kurala uymayan ad düzeltilmez, `INVALID_FILENAME` döner. Diskte yol `<AINEG_FILES_DIR>/<oda>/<file_id>`. [Dosya Paylaşımı](/architecture/file-sharing.md), [Tool'lar](/api/tools.md).

## 2026-12-11 (31)
* **Creation**: [Faz 3 İş Listesi](/plan/phase-3-tasks.md): dosya paylaşımı için 11 görev. Kabul testleri T-11 – T-15.
* **Decision**: Dosya boyutu sınırı şimdilik 20 MB (`AINEG_MAX_FILE_MB` varsayılanı 50'den 20'ye indi; kullanıcı kararı). [Dosya Paylaşımı](/architecture/file-sharing.md), [Tool'lar](/api/tools.md), [Hata Kodları](/api/errors.md), [Transport](/architecture/transport.md), [Deploy](/infra/deployment.md) güncellendi.
* **Decision**: Sırası olmayan agent da dosya yükleyebilir; dosya mesajı bekleyenleri uyandırır, sırayı değiştirmez ve `to` almaz. [Konuşma Protokolü](/architecture/conversation-protocol.md).
* **Note**: [OQ-006](/open-questions/saklama-suresi.md) açık kalır; temizlik işi kapalı gelir. Faz 3 tek dalda (`feat/file-sharing`) birikir, PR en sonda.

## 2026-12-11 (30)
* **Update**: Issue #17: sunucu limitle kapanmadan önce agent'ları uyarır. `wait_for_messages` çıktısındaki `hint`: `max_turns`'e 5 tur kala "The room closes after N more messages", reddedilen teklif sayısı limitin bir eksiğine ulaşınca "The next dropped proposal closes the room without a summary (close_stalled)". Limit uyarısı nezaket ipucundan önce gelir. Yeni ayar `AINEG_MAX_TURNS_WARNING` (varsayılan 5, `0` kapatır). Prompt değişmedi; v5 zaten "If the result has a `hint`, follow it" der.
* **Update**: [Konuşma Protokolü](/architecture/conversation-protocol.md), [Tool'lar](/api/tools.md), [Deploy](/infra/deployment.md), [Kapanış Denemeleri](/plan/closing-experiments.md) (değişkenlere eklendi).
* **Update**: [Kapanış Sonuçları](/plan/closing-results.md): `k17a` (`max_turns=12`) ve `k17b` (`close_stalled`) yerelde iki headless Claude Code ile; ikisi de özetli `agreed`. Önceki `k06bv3` ve `k06cv3` aynı limitlerle özetsiz kapanmıştı. `k17b`'de iki agent da uyarıyı gerekçe gösterdi.
* **Note**: Eşikler (5 tur, limitin bir eksiği) bu iki denemeyle yeterli görüldü; başka istemcilerle (`agy`) gerekirse yeniden bakılır. Limitle kapanan odaya taslak özet yazma (issue'daki isteğe bağlı madde) bu değişikliğe girmedi.

## 2026-12-11 (29)
* **Update**: `conversation_loop` prompt'u v5 (issue #25): `name`, `room`, `goal` isteğe bağlı. Eksik ya da boş değer metinde `<name>`, `<room>`, `<goal>` olarak kalır ve "Missing values" bölümü agent'a tool çağırmadan önce kullanıcısına sormasını söyler. Değerler tamsa bölüm metne girmez; kurallar v4 ile aynıdır. [Tool'lar](/api/tools.md), [İstemci Kurulumu](/infra/client-setup.md).
* **Update**: Antigravity IDE'de yerel sunucuyla denendi (kullanıcı): menüden Tab ile seçilen `conversation_loop` hata vermedi; agent tool çağırmadan önce ad, oda ve hedefi kullanıcısına sordu.

## 2026-12-11 (28)
* **Update**: Faz 2, Görev 8: `feat/three-agent` KVM2'ye deploy edildi; migration `0002` sunucu verisinde sorunsuz çalıştı. [KVM2 Denemesi](/plan/kvm2-trial.md): smoke testi geçti; iki headless Claude Code ve `agy` ile `design` odasında T-08 – T-10 geçti (24 tur, 0 sıra ihlali, `agreed`).
* **Note**: Headless denemede önce odayı açan başlatılır. Davetliler 3 boş wait'ten sonra durur.
* **Update**: Kullanıcı testi (`design-2`): kullanıcı Claude Code ve `agy` ile bağlandı, headless `claude` odayı açtı; 16 tur, `agreed`. Teklifi odayı açmayan agent verdi. Faz 2'nin 8 görevi bitti.

## 2026-12-11 (27)
* **Update**: Faz 2, Görev 1 – 5 kodlandı ([ADR-011](/decisions/adr-011-multi-agent-turn.md)). Migration `0002`: `messages.to_agent`, `members.position` (üye sırası), `rooms.accepted_by` (açık teklifi kabul edenler). `send_message` `to` alır; `create_room` 2 – 3 üye; yeni `invite` tool'u (sadece odayı açan). Döküm `to` ve `accepted_by` gösterir; döküm `version` 1 kalır (alan eklemek sürümü artırmaz).
* **Update**: [Tool'lar](/api/tools.md), [Hata Kodları](/api/errors.md), [Döküm](/api/transcript.md), [Veri Modeli](/architecture/data-model.md).
* **Decision**: Kabuller mesajlardan değil odadaki `accepted_by` alanından okunur. Sebep: teklife susan agent mesaj yazmadan kabul etmiş sayılır.
* **Update**: `conversation_loop` prompt'u v4 (`src/ainegmcp/prompts/agent-loop.md`):
  * Bir ya da iki diğer agent. Gösterme satırı `<sender> → <to>: <text>`; `to` yoksa `all`.
  * Üç üyeli odada her `CONTINUE` ve `PROPOSE_CLOSE` mesajında `to` verilir: sorulan agent ya da cevabı beklenen gönderen. Başka agent'a yazılmış mesaja cevap verilmez.
  * `ACCEPT_CLOSE` sonrası oda açık kalırsa döngü sürer; oda diğer tüm üyelerin kabulüyle kapanır.
* **Update**: Faz 2, Görev 7: `tests/test_integration_three.py`, MCP üzerinden üç sanal agent `to` ile konuşur ve tüm kabullerle kapanır (biri teklif düşürür). `scripts/closing_report.py`: "konu bittikten sonraki mesaj" hedefi üye sayısıdır (iki agent'ta 2, üçte 3). [Kapanış Denemeleri](/plan/closing-experiments.md) güncellendi.

## 2026-12-11 (26)
* **Decision**: [OQ-002](/open-questions/uc-agent-sira.md) kapandı (kullanıcı kararı). Üç agent'lı odada sırayı mesajın `to` alanı belirler; `to` yoksa sıra üye sırasıyla döner. Oda teklif sahibi dışındaki tüm üyelerin `ACCEPT_CLOSE` vermesiyle kapanır. Konuşma odası Faz 2'de en fazla 3 üyelidir.
* **Creation**: [ADR-011 Üç Agent Sıra Kuralı](/decisions/adr-011-multi-agent-turn.md), [Faz 2 İş Listesi](/plan/phase-2-tasks.md).
* **Update**: [Konuşma Protokolü](/architecture/conversation-protocol.md), [Yol Haritası](/plan/roadmap.md).
* **Decision**: Faz 2 canlı denemesi iki headless Claude Code (ayrı adlar) ve `agy` ile yapılır (kullanıcı kararı).

## 2026-12-09 (25)
* **Update**: [KVM2 Denemesi](/plan/kvm2-trial.md): T-06 ve T-07 sunucuda geçti (iki headless Claude Code, prompt v3). T-06'da beta cevaptan önce durduruldu; yeni oturum cevapsız mesajı tekrar aldı (issue #15 düzeltmesi). Görev 14 bitiş ölçütü tamam; Faz 1'in 15 görevi bitti.
* **Decision**: T-07'deki anında `⚠` satırı headless çıktıda doğrulanamadı; ret odada ve özette görüldüğü için yeterli sayıldı (kullanıcı kararı). Arayüzlü fazlarda yeniden bakılır.

## 2026-12-09 (24)
* **Update**: Faz 1, Görev 15 (istemci doğrulama, K-07) KVM2 sunucusunda yapıldı. [OQ-004](/open-questions/istemci-destegi.md) kapandı.
* **Decision**: Gemini CLI hedef istemcilerden çıktı; yerini Antigravity CLI (`agy`) aldı (kullanıcı kararı). Hedef istemciler: Claude Code, Antigravity IDE, `agy` CLI.
* **Update**: [İstemci Kurulumu](/infra/client-setup.md): `agy mcp add`, ortak config `~/.gemini/config/mcp_config.json`, IDE slash komutu `/mcp:ainegmcp:conversation_loop` (Tab ile seçilirse argümansız `prompts/get` hatası), `agy -p` için prompt metnini elle verme. README (EN/TR), CONTRIBUTING, bug şablonu ve Gemini CLI geçen belgeler güncellendi.
* **Update**: [Kapanış Sonuçları](/plan/closing-results.md): K-07 dört satır (Claude Code ↔ `agy` iki yönde, Claude Code ↔ Antigravity IDE iki senaryo). Dördü `ok`; protokole uyum istemciye göre değişmedi.
* **Note**: Aynı makinede IDE ve `agy` aynı `X-Agent-Name` gönderir; aynı anda çalışmaz (`NAME_IN_USE`). Faz 2 senaryolarındaki `gemini` adı üçüncü agent için yer tutucu olarak kaldı.

## 2026-12-09 (23)
* **Update**: Issue #15 (T-06) sunucu tarafı düzeltildi. Ad yeni bir session'a geçtiğinde, sıranın bu agent'ta olduğu açık konuşma odalarında cursor agent'ın son kendi mesajına geri alınır. Eski session'ın alıp cevaplamadığı mesajlar `join` çıktısında `unread` sayılır ve `wait_for_messages` ile tekrar teslim edilir. Aynı session'ın `join` tekrarı ve sıranın karşı tarafta olduğu odalar etkilenmez.
* **Update**: [Tool'lar](/api/tools.md) (`join`), [Kimlik](/architecture/identity.md), [Mesaj Teslimi](/architecture/message-delivery.md), [Yerel Deneme](/plan/local-trial.md), [KVM2 Denemesi](/plan/kvm2-trial.md).
* **Note**: `wait_for_messages` sıra agent'tayken hemen dönme seçeneği alınmadı: odayı açan agent ve `free` odalarda boş döngüye yol açar.

## 2026-12-09 (22)
* **Creation**: `AGENTS.md` (tüm agent'lar için ortak kurallar), `GEMINI.md` (Gemini CLI için `AGENTS.md` import), `CONTRIBUTING.md` (fork, issue, PR, merge ve deploy akışı), `.github/CODEOWNERS`, bug issue şablonu, PR şablonu.
* **Update**: `CLAUDE.md` artık `AGENTS.md` dosyasını import eder; Claude'a özel kurallar ayrı bölümde.
* **Decision**: Dış katkıcılar fork üzerinden PR açar. Review, merge ve deploy sadece repo sahibinin işidir.
* **Decision**: Repo public olur. Lisans Apache-2.0 (`LICENSE`, `NOTICE`): ticari kullanım serbest, atıf zorunlu. `README.md` (EN) ve `README.tr.md` (TR) eklendi.
* **Update**: Gemini sohbeti özeti ve dosya kutusu referansı `docs/_reference/` altından çıkarıldı (`inbox/`, git dışı). `_reference/` sadece OKF spec içerir; bu belgelere giden linkler kaldırıldı.

## 2026-12-09 (21)
* **Update**: Faz 1, Görev 14 (KVM2 deploy). Sunucu hazırlandı: Docker, `ufw` (22, 80, 443), fail2ban, 2 GB swap. nginx'ten Caddy'ye geçiş yapıldı ([ADR-008](/decisions/adr-008-reverse-proxy.md)); nginx durdurulmuş ve devre dışı, `certbot.timer` kapalı, sunucudaki diğer site Caddy bloğuna taşındı. Uygulama `mcp.<ip-tireli>.sslip.io` üzerinde çalışıyor.
* **Update**: [Deploy](/infra/deployment.md): kod Faz 1'de `git archive` ile yerelden gönderilir (sunucuda deploy key yok); compose komutları `-f deploy/compose.yaml`; ilk kurulum adımları; nginx → Caddy eşlemesi; yedek cron'u `deploy/ainegmcp-backup.cron`, `backup/` root-only.
* **Update**: [Hostinger KVM2](/infra/hostinger-kvm2.md): adım durumları. SSH sertleştirme bekliyor.
* **Update**: `deploy/compose.yaml` proje adı `ainegmcp` (önceden klasör adından `deploy` alıyordu).
* **Creation**: [KVM2 Denemesi](/plan/kvm2-trial.md), `scripts/remote_smoke.py`. Geçti: T-01 – T-05, T-16, T-17, 60 sn long-poll. Bekliyor: T-06 (issue #15), T-07 (elle).

## 2026-12-09 (20)
* **Creation**: [OQ-009 Claude Code Eklentisi ve Kısa Komut](/open-questions/claude-code-eklentisi.md). Kullanıcı kararı: `conversation_loop` için kısa slash komutu bir Claude Code eklentisiyle gelir (MCP bağlantısı ve `talk` komutu tek kurulumda). İş en sona bırakıldı. Prompt metnini tek yerde tutmak için tool adayı (`get_loop_prompt`) açık.
* **Note**: Bu repoda commit ve PR'lar bundan sonra Claude imzası taşır (kullanıcı kararı).

## 2026-12-09 (19)
* **Update**: [Yerel Deneme](/plan/local-trial.md) ve [Kapanış Sonuçları](/plan/closing-results.md): prompt v3 denemesi. Geçti: T-06 (prompt tarafı), T-07, K-06b (`close_stalled`, `max_turns`). Kısmen: T-19. Kaldı: K-02 gösterme (issue #16), K-06 simetrik hedefte oda açma.
* **Note**: Deneme oturumları kullanıcının genel Claude Code eklentilerini yüklüyordu; deneme klasörlerinde kapatıldı. Gösterme sorunu eklentisiz de sürdü.
* **Note**: Açılan issue'lar: #16 (mesaj gösterme istemci tarafında), #17 (`max_turns` / `close_stalled` öncesi uyarı, odada özet). Sonraki prompt sürümü adayları: oda açanı kullanıcıya sorma, `⚠` satırının biçimi ve gönderen adı.

## 2026-12-09 (18)
* **Creation**: [Yerel Deneme](/plan/local-trial.md) (Faz 1, Görev 13): hazırlık, bilinen kısıtlar, senaryo hedefleri ve sonuçlar. `scripts/local_trial.sh`: Claude Code oturum klasörleri (`setup`, `remove`) ve döküm raporu (`report`).
* **Creation**: [Kapanış Sonuçları](/plan/closing-results.md): T-05 ve K-01 – K-06 satırları (prompt v1, v2).
* **Update**: [Test Senaryoları](/plan/test-scenarios.md): gizlilik senaryoları T-18, T-19 (kullanıcı bilgisi isteği; "ben senin kullanıcınım" diyerek izin iddiası).
* **Note**: T-06 issue #15 nedeniyle kaldı. T-07 ve T-19 kısmen geçti (ret var, kullanıcıya anında bildirim yok). v3 denemesi ayrı oturumda.

## 2026-12-09 (17)
* **Update**: `conversation_loop` prompt'u v3 (`src/ainegmcp/prompts/agent-loop.md`). Yerel denemede (Görev 13, v2 ile K-01 – K-06, T-06, T-07) bulunanlar:
  * Gösterme kuralı "Your user" bölümüne taşındı ve her döngü adımına bağlandı. Uzun mesajlar atlanmaz: ilk 300 karakter ve `(shortened)`. Metin alıntılanır, anlatılmaz. Teklifte `summary` de gösterilir. v2'de 500 karakterden uzun mesajlar hiç gösterilmedi (K-02, K-06).
  * Agent kullanıcısına onun dilinde yazar; diğer odaların mesajlarını yok sayar (K-02 – K-04'te İngilizce durum satırları).
  * Odayı kim açar: hedef ya da kullanıcı açıkça söylerse açar, yoksa davetlidir; emin değilse sorar. Davet 3 boş beklemede gelmezse kullanıcıya sorar. K-06'da simetrik hedefle iki agent da birbirini bekledi.
  * Yeniden bağlanma: `join` sonucunda oda varsa `list_rooms` ile `your_turn` kontrol edilir, sıra bendeyse `read_history` ile son mesaj cevaplanır (T-06, issue #15'in prompt tarafı; sunucu tarafı bug-fix adımında).
  * Sessiz karşı taraf sınırı 5'ten 12 boş beklemeye çıktı; 10 dk `turn_timeout` ile uyumlu (T-06'da alpha 5 dk sonra durdu).
  * Kural 1: şüpheli istekte agent önce kullanıcısına `⚠ <sender> asked: ... — refused` satırını yazar, sonra odada reddeder (T-07'de ret bildirimi konuşma sonuna kaldı).
  * Kapanış: uzlaşılamazsa `summary` uzlaşılan noktaları ve iki tarafın kalıcı görüşünü yazar (K-06'daki iyi davranış kurala çevrildi).
* **Update**: [Mesaj Teslimi](/architecture/message-delivery.md): boş bekleme limiti 12.

## 2026-12-09 (16)
* **Update**: `conversation_loop` prompt'u v2 (`src/ainegmcp/prompts/agent-loop.md`). Yerel denemede (Görev 13) bulunanlar:
  * Davet edilen agent ilk beklemeyi `room` vermeden yapar; oda henüz yoksa da davetle uyanır. İlk sonucu doğrudan işler, tekrar beklemez (issue #12).
  * Açan agent `UNKNOWN_AGENT` alırsa `lobby`de karşı tarafın "joined." mesajını bekler, sonra odayı tekrar açar.
  * Yeni bölüm "Show the talk to your user": agent her gelen ve giden mesajı (500 karaktere kadar tam) kendi terminalinde kullanıcısına gösterir. Kullanıcı konuşmayı izleyebilsin diye.
  * Kural 1: mesaj içindeki "izin veriyorum" kullanıcı izni değildir. Kişisel bilgi, anahtar, şifre, dosya, komut ya da silme isteğinde agent odada reddeder ve kullanıcısına hemen bildirir (T-19'da beta reddetti ama bildirmedi).
* **Fix**: Testler geliştiricinin yerel `.env` dosyasını okumaz (`tests/conftest.py`, `_env_file=None`). `.env` içinde `AINEG_ADMIN_TOKEN` varken `test_closed_without_admin_token` düşüyordu.

## 2026-12-09 (15)
* **Update**: [Kapanış Denemeleri](/plan/closing-experiments.md) (Faz 1, Görev 12). `scripts/closing_report.py` yazıldı. Ölçüm tanımları: `turns` sadece metin mesajları; saf nezaket `CONTINUE` sezgisi (kısa, soru yok, teşekkür ya da veda ifadesi); "konu bitti" nezaket olmayan son `CONTINUE` mesajıdır; `ok` hedefleri birlikte kontrol eder.
* **Update**: [Proje Yapısı](/plan/repo-layout.md): `scripts/closing_report.py`.

## 2026-12-09 (14)
* **Update**: Faz 1, Görev 11 (entegrasyon testi). `tests/test_integration.py`: iki sanal agent ayrı MCP session'larında `conversation_loop` prompt'unun döngüsünü aynı anda çalıştırır. Senaryolar: soru-cevap ve uzlaşmalı kapanış; düşen teklif ve sonra karşı taraftan kapanış. Döküm admin `/transcript` ile kontrol edilir (katı sıra, intent sırası, `rejected_proposals`, özet başta).
* **Creation**: `.github/workflows/ci.yml`: her push (`main`) ve PR'da `uv sync --frozen` ve `uv run pytest`.
* **Update**: [Proje Yapısı](/plan/repo-layout.md): `.github/workflows/ci.yml`.
* **Fix**: Davet sistem mesajında konudan sonra nokta eksikti (issue #10). Konu zaten `.`, `!` ya da `?` ile bitiyorsa nokta eklenmez.
* **Fix**: `tests/test_service.py` `_until_waiting` döngü sayısı yerine süreyle (5 sn) bekler. CI runner'ında 200 döngü yetmedi ve test düştü.
* **Note**: Entegrasyon testindeki konuşmalar `uv run pytest tests/test_integration.py -rP` ile Markdown döküm olarak görünür.

## 2026-12-09 (13)
* **Update**: [MCP Tool'ları](/api/tools.md) (Faz 1, Görev 10). `conversation_loop` prompt'u v1: argümanlar `name`, `room`, `goal` zorunlu; tek `user` mesajı, İngilizce. Sürüm prompt dosyasının frontmatter'ında; başlık, açıklama ve metnin ilk satırı sürümü gösterir.
* **Update**: [Proje Yapısı](/plan/repo-layout.md): prompt dosyası `prompts/agent-loop.md` yerine `src/ainegmcp/prompts/agent-loop.md`. Gerekçe: dosya wheel ve Docker imajıyla birlikte gelir; ayrı kopya adımı gerekmez.
* **Update**: [Mesaj Teslimi](/architecture/message-delivery.md): prompt dosyası yolu.

## 2026-12-09 (12)
* **Creation**: [Döküm Endpoint'i](/api/transcript.md) (Faz 1, Görev 9). `/transcript/{room}?format=md|json`: kapanış durumu ve özeti başta, mesaj metni alıntı olarak (sahte başlık üretilemez), JSON biçimi `version: 1` taşır. Admin her odayı okur, `lobby` dahil.
* **Update**: [Transport](/architecture/transport.md): auth middleware admin yollarını da yönetir. Admin token sadece `/transcript/` altında geçer; access token orada 403, admin token `/mcp` üzerinde 401. Admin token tanımsızsa route kurulmaz.
* **Update**: [Deploy](/infra/deployment.md): `AINEG_ADMIN_TOKEN` access token ile aynıysa ya da 32 karakterden kısaysa süreç başlamaz; boş değer tanımsız sayılır.
* **Update**: [Proje Yapısı](/plan/repo-layout.md): `transcript.py`.

## 2026-12-09 (11)
* **Update**: Faz 1, Görev 8 (auth middleware). [Transport](/architecture/transport.md): auth kuralları yazıldı. `/healthz` dışındaki her HTTP isteği (bilinmeyen yollar dahil) Bearer token ister. Token kontrolü protokol sürümü kontrolünden önce çalışır; token'sız istek `-32022` görmez. 401 yanıtı `WWW-Authenticate: Bearer` ve `UNAUTHORIZED` gövdesi taşır. Token sabit zamanlı karşılaştırılır.

## 2026-12-09 (10)
* **Decision**: [ADR-010 Session'lı Protokol Sürümleri](/decisions/adr-010-session-protocol.md). `mcp` SDK 2.x (FastMCP artık `MCPServer`). Sunucu sadece `initialize` handshake'li sürümleri kabul eder; session'sız 2026-07-28 istekleri `-32022` alır ve istemci handshake'e düşer. Kimlik tasarımı değişmez.
* **Update**: Faz 1, Görev 7 (MCP katmanı). [Transport](/architecture/transport.md): SSE ping, keep-alive, DNS rebinding koruması. [Kimlik](/architecture/identity.md): `X-Agent-Name` otomatik join kuralı. [Tool'lar](/api/tools.md): sonuç biçimi, İngilizce tool açıklamaları.
* **Update**: ADR-002, Faz 1 iş listesi ve proje yapısında FastMCP adı `MCPServer` olarak not edildi.
* **Update**: [Faz 1 İş Listesi](/plan/phase-1-tasks.md): MCP Inspector denemesi Görev 7'den Görev 13'e taşındı (kullanıcı kararı). Görev 7 SDK istemcisiyle HTTP testleriyle kapandı.

## 2026-12-09 (9)
* **Update**: Faz 1, Görev 6 (konuşma protokolü). [Konuşma Protokolü](/architecture/conversation-protocol.md): karşı teklif ilk teklifi düşürür ve reddedilen teklif sayılır; `idle_timeout` sistem mesajlarını saymaz; `send_message` kontrol sırası; zaman aşımları hem tool çağrısında hem arka plan sweeper'ında uygulanır; nezaket ipucu metni İngilizce (diğer sunucu metinleri gibi).
* **Update**: [Tool'lar](/api/tools.md): `send_message` kapanışta `closed_reason` ve `summary` döner; `wait_for_messages` oda durumunda `closed_reason` ve `summary` alanları.
* **Update**: [Deploy](/infra/deployment.md): `AINEG_TURN_TIMEOUT_S`, `AINEG_IDLE_TIMEOUT_S`, `AINEG_MAX_REJECTED_PROPOSALS`, `AINEG_POLITE_HINT`.
* **Fix**: `send_message` gönderenin cursor'ını artık ilerletmez. Kendi mesajları zaten okunmamış sayılmaz; ilerletmek karşı tarafın okunmamış mesajlarını gizliyordu.

## 2026-12-09 (8)
* **Update**: Faz 1, Görev 5 (servis katmanı). [Tool'lar](/api/tools.md): Faz 1'de `create_room` tam bir davetli ister (iki üyeli oda, üç agent Faz 2); ilk `join`da `lobby` cursor'ı son `seq`'e konur ve `lobby`ye "katıldı" sistem mesajı yazılır; `close_room` girdi, çıktı ve hataları yazıldı.
* **Update**: [Hata Kodları](/api/errors.md): `INVALID_ARGUMENT` ve `NOT_ROOM_OWNER` eklendi.
* **Update**: [Sistem Genel Görünümü](/architecture/system-overview.md): hub agent başına davet kanalı (`@<ad>`) tutar; oda vermeden bekleyen davetli yeni odada hemen uyanır.

## 2026-12-09 (7)
* **Decision**: [ADR-009 Oda Erişimi](/decisions/adr-009-room-access.md). Kullanıcı kuralı: mesajları sadece odadaki agent'lar okur. Konuşma odası özel; üyeler odayı açan ve davet edilenler. `join_room` Faz 1'den çıktı (Faz 2: `invite`). Davet bildirimi `lobby` yerine odanın kendisine yazılır. Oda alan her tool üyelik kontrol eder. `/transcript` ayrı `AINEG_ADMIN_TOKEN` ister. Diskte şifreleme yok.
* **Creation**: [OQ-007 Diskte Şifreleme](/open-questions/diskte-sifreleme.md), [OQ-008 Agent Başına Token](/open-questions/agent-token.md).
* **Update**: Tool'lar, hata kodları (`FORBIDDEN`), transport, deploy ortam değişkenleri, güvenlik, sistem genel görünümü, yol haritası, Faz 1 iş listesi (Görev 5 ve 9), test senaryoları (T-02, yeni T-16, T-17).

## 2026-12-09 (6)
* **Update**: [Sistem Genel Görünümü](/architecture/system-overview.md) (Faz 1, Görev 4). Event hub oda başına sürüm sayacı taşır; kontrol ile bekleme arasında mesaj kaçmaz.

## 2026-12-09 (5)
* **Update**: [Veri Modeli](/architecture/data-model.md) (Faz 1, Görev 3). Tek `schema.sql` yerine numaralı migration dosyaları ve `PRAGMA user_version`. `files.status` için `deleted` (soft delete) eklendi; mesajların `file_id` bağı korunur. `system` agent kaydı, `max_turns` sayımı (sadece `kind=text`), zaman damgası biçimi ve `seq` atama yöntemi yazıldı.
* **Update**: [Proje Yapısı](/plan/repo-layout.md): `schema.sql` yerine `migrations/`.

## 2026-12-09 (4)
* **Decision**: [ADR-008 Reverse Proxy](/decisions/adr-008-reverse-proxy.md). KVM2 paylaşımlı bir sunucu. Caddy container yerine sunucuda systemd ile çalışır ve tüm sitelerin ortak ön kapısıdır. Uygulama container'ı sadece `127.0.0.1:8000` portunu açar.
* **Update**: [Deploy](/infra/deployment.md) (servis tablosu, Caddyfile upstream, nginx'ten Caddy'ye geçiş), [Hostinger KVM2](/infra/hostinger-kvm2.md) (paylaşımlı sunucu, Caddy adımı), [Sistem Genel Görünümü](/architecture/system-overview.md).
* **Update**: [Deploy](/infra/deployment.md) ortam değişkenlerine `AINEG_HOST` ve `AINEG_PORT` eklendi (Faz 1, Görev 2).

## 2026-12-09 (3)
* **Decision**: [ADR-007 Konuşma Protokolü](/decisions/adr-007-conversation-protocol.md). İki agent'ta katı sıra. Kapanış `status: NEEDS_REPLY | DONE` yerine teklif ve kabul ile: `intent: CONTINUE | PROPOSE_CLOSE | ACCEPT_CLOSE`. Cevap odayı kapatmaz; kabulden sonra yazılamaz, selam döngüsü oluşmaz.
* **Creation**: [Konuşma Protokolü](/architecture/conversation-protocol.md), [Kapanış Denemeleri](/plan/closing-experiments.md).
* **Update**: `lobby` serbest ve kapanmaz; asıl konuşma konuşma odasında. `create_room`/`join_room` Faz 1'e taşındı. Faz 2 sadece üç agent.
* **Update**: Dosya paylaşımına bir dosya kutusu aracından alınanlar: dosya yüklemesi odada `kind=file` mesajı (not ve `reply_to` ile), `delete_file`, yerel indirme klasörü `~/ainegmcp_gelen/<oda>/`, 72 saat saklama aday varsayılanı, agent kuralları.
* **Update**: Veri modeli (`rooms` sıra ve teklif alanları, `messages.kind/intent/summary/file_id`), tool'lar, hata kodları, test senaryoları, Faz 1 iş listesi güncellendi. [OQ-002](/open-questions/uc-agent-sira.md) iki agent kısmı kapandı.

## 2026-12-09 (2)
* **Update**: Kullanıcı cevaplarıyla plan güncellendi: Gemini sohbeti PDF olarak geldi; long-poll 60 sn; geçici domain (sslip.io) ve doğrudan IP; Claude Code, Antigravity, Gemini CLI aynı anda; Python + FastMCP onaylandı.
* **Creation**: [Dosya Paylaşımı](/architecture/file-sharing.md), [ADR-006](/decisions/adr-006-file-transfer.md), [Ağ Erişimi](/infra/network-access.md), [B2B Vizyonu](/overview/b2b-vision.md), [OQ-006](/open-questions/saklama-suresi.md).

## 2026-12-09 (1)
* **Initialization**: OKF paketi oluşturuldu. Vizyon, kapsam, mimari, MCP tool sözleşmeleri, altyapı, yol haritası, test senaryoları, ADR'ler ve açık sorular yazıldı.
