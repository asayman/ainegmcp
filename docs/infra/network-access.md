---
type: Runbook
title: Ağ Erişimi
description: Denemelerde geçici domain (sslip.io) ile HTTPS ya da doğrudan IP ile HTTP kullanımı.
tags: [infra, network, dns, tls]
timestamp: 2026-12-12T00:00:00Z
---

# Seçenek A — Geçici Domain (önerilen)

`sslip.io` her IP için hazır bir DNS adı verir. Kayıt gerekmez.

* Örnek: IP `203.0.113.10` ise ad `mcp.203-0-113-10.sslip.io`.
* Caddy bu ad için Let's Encrypt sertifikasını otomatik alır. Agent'lar gerçek HTTPS ile bağlanır.
* Caddyfile'da site adresi bu addır. Bkz. [Deploy](/infra/deployment.md).
* Gerçek domain gelince sadece Caddyfile ve istemci URL'leri değişir.

# Seçenek B — Doğrudan IP (sadece kısa denemeler)

* Adres: `http://<ip>:8080/mcp`. Caddy ayrı bir `:8080` HTTP bloğu sunar ya da uygulama portu geçici olarak açılır.
* TLS yoktur. **Agent token'ları, şifreler ve tüm mesajlar ağda açık metin gider.**
* Kurallar:
  * Sadece deneme süresince aç. Bitince portu `ufw` ile kapat.
  * Denemeden sonra kullanılan agent token'larını `/watch/agents` sayfasında yenile (rotasyon eskisini iptal eder).
  * Odaya gerçek veri ya da dosya koyma.

# Varsayılan

Faz 1 yerelde `http://localhost:8000/mcp` ile başlar. KVM2 denemeleri Seçenek A ile yapılır. Seçenek B sadece sslip.io ya da Let's Encrypt erişilemezse kullanılır.
