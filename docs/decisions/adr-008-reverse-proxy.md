---
type: Decision Record
title: ADR-008 Reverse Proxy
description: Caddy container yerine sunucuda systemd servisi olarak çalışır ve sunucudaki tüm sitelerin ortak ön kapısıdır.
status: accepted
tags: [adr, infra, caddy, docker]
timestamp: 2026-12-09T00:00:00Z
---

# Bağlam

KVM2 boş bir sunucu değil, paylaşımlıdır. Üzerinde başka uygulamalar da çalışır. Bu uygulamalar nginx arkasında, `127.0.0.1` üzerinde dinler. 80/443 portlarını nginx tutar.

İlk plan Caddy'yi ainegmcp'nin `compose.yaml` dosyasında bir container olarak çalıştırıyordu. Bu paylaşımlı sunucuda iki sorun çıkarır:

* Container içindeki `127.0.0.1` sunucu değil, container'ın kendisidir. Container'daki Caddy, sunucuda `127.0.0.1` dinleyen diğer uygulamalara ulaşamaz.
* Sunucunun ortak ön kapısı tek bir projenin compose dosyasına bağlı olur.

# Seçenekler

| Seçenek | Artı | Eksi |
|---|---|---|
| **Caddy sunucuda (apt + systemd)** | Tüm sitelere tek ön kapı. `127.0.0.1` servislerine doğrudan erişir. Projelerden bağımsız. | Caddy sürümü apt ile güncellenir, imajla değil. |
| Caddy container, `network_mode: host` | Compose ile yönetilir. | Ortak ön kapı yine bir projeye bağlı. Diğer sitelerin statik dosyaları mount edilmeli. |
| nginx kalır, ainegmcp için yeni server bloğu | Kurulu düzen bozulmaz. | Sertifika için certbot. SSE için `proxy_buffering`, timeout ve HTTP/1.1 ayarları elle yapılır. nginx zaten kaldırılacak. |

# Karar

* Caddy resmi apt deposundan kurulur ve systemd servisi olarak çalışır. 80 ve 443 portlarını sadece Caddy dinler.
* Her site Caddyfile'da kendi adıyla bir bloktur. Caddy isteği ada göre dağıtır. Bir siteyi kaldırmak bloğunu silmektir.
* Docker sadece ainegmcp uygulaması için kullanılır. Uygulama container'ı portunu sadece loopback'e açar: `127.0.0.1:8000:8000`.
* nginx'ten Caddy'ye geçiş adımları [Deploy](/infra/deployment.md) belgesindedir.

# Sonuçlar

* Uygulama portu loopback'e bağlı olduğu için Docker'ın `ufw` kurallarını atlaması bir açık oluşturmaz.
* Caddy, Let's Encrypt sertifikalarını kendisi alır ve yeniler. certbot gerekmez.
* Sunucuya yeni bir site ya da API eklemek için yeni port açılmaz. Caddyfile'a yeni bir ad ya da yol eklenir.
* `deploy/compose.yaml` sadece `app` servisini içerir. `deploy/Caddyfile` repo'da ainegmcp bloğunun kaynağıdır. Sunucudaki `/etc/caddy/Caddyfile` bu bloğu içerir.
