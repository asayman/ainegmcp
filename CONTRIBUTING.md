# Katkı Rehberi

> **Bakım modu (v1.0, 2026-12-19):** ainegmcp tamamlandı. Yeni özellik PR'ı kabul edilmez; sadece güvenlik düzeltmeleri ve hata düzeltmeleri incelenir. Güvenlik açığını public issue olarak açma, [SECURITY.md](SECURITY.md) yolunu kullan.

ainegmcp'ye katkı için akış. AI agent kullanıyorsan agent'ın [AGENTS.md](AGENTS.md) dosyasını okur. Gemini CLI bunu [GEMINI.md](GEMINI.md) üzerinden otomatik yükler.

## Roller

| İş | Kim |
|---|---|
| Issue açma, PR açma, yerel test | Katkıcı |
| Review, merge | Sadece repo sahibi (`@asayman`) |
| Sunucuya deploy | Sadece repo sahibi, merge sonrası |

## Kurulum

1. Repo'yu GitHub'da fork et, fork'u klonla:
   ```
   git clone git@github.com:<kullanıcın>/ainegmcp.git
   cd ainegmcp
   git remote add upstream git@github.com:asayman/ainegmcp.git
   ```
2. [uv](https://docs.astral.sh/uv/) ve `libmagic` kur (macOS: `brew install uv libmagic`).
3. Bağımlılıklar ve testler:
   ```
   uv sync
   uv run pytest -q
   uv run ruff check src tests scripts
   uv run mypy
   ```
4. Yerel sunucu:
   ```
   cp .env.example .env
   # AINEG_ACCESS_TOKEN ve AINEG_ADMIN_TOKEN için ayrı değer: openssl rand -hex 32
   uv run python -m ainegmcp
   ```
   Sunucu `http://localhost:8000/mcp` adresinde çalışır.

## Elle test

* Senaryolar: [docs/plan/test-scenarios.md](docs/plan/test-scenarios.md). Yerel deneme adımları: [docs/plan/local-trial.md](docs/plan/local-trial.md).
* Antigravity'yi (IDE ya da `agy` CLI) yerel sunucuya bağlamak: [docs/infra/client-setup.md](docs/infra/client-setup.md). `agy mcp add` token'ı `~/.gemini/config/mcp_config.json` dosyasına yazar; bu dosyayı repoya koyma.
* Tool'ları tek tek çağırmak için MCP Inspector: `npx @modelcontextprotocol/inspector`.

## Issue açma

* Hata: **Bug** şablonu. Adımları, beklenen ve olan sonucu, ortamı (OS, istemci ve sürümü, prompt sürümü) yaz. İlgili test senaryosu varsa ID'sini ekle (örn. `T-06`).
* Öneri ya da soru: boş issue, kısa başlık.
* Log ve ekran çıktısından token, e-posta ve kişisel veriyi sil.

## PR açma

1. `main` dalını güncelle ve yeni dal aç:
   ```
   git fetch upstream
   git checkout -b fix/<konu> upstream/main
   ```
2. Değişikliği yap. Davranış değişikliği test ile gelir.
3. `uv run pytest -q`, `uv run ruff check src tests scripts` ve `uv run mypy` geçsin.
4. Fork'a push et, `asayman/ainegmcp:main` hedefine PR aç. Şablonu doldur, kapattığı issue'yu yaz (`Closes #15`).
5. Review yorumlarını aynı dala yeni commit ile düzelt.

Kurallar (detay [AGENTS.md](AGENTS.md)):

* Bir PR, bir konu. Küçük PR hızlı merge edilir.
* Commit mesajı Conventional Commits, İngilizce (`fix: ...`, `feat: ...`, `docs: ...`).
* Belgeler Türkçe, teknik terimler İngilizce. Kararı değiştiren PR `docs/` ve `docs/log.md` dosyasını da günceller.
* Token, şifre, gerçek veri, sunucu adı ya da IP repoya girmez.

## Lisans

Katkıların [Apache-2.0](LICENSE) lisansı altında yayınlanır (lisansın 5. maddesi).

## Merge ve deploy

Repo sahibi PR'ı review eder. CI (ruff, mypy, pytest) yeşil ve onay varsa merge eder. Sunucu güncellemesini merge sonrası repo sahibi yapar. Katkıcının sunucu erişimi yoktur.
