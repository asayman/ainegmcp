---
type: Runbook
title: Hostinger KVM2 Hazırlığı
description: Boş KVM2 sunucusunu ainegmcp için sıfırdan hazırlama adımları.
resource: https://hpanel.hostinger.com/
tags: [infra, hostinger, vps, runbook]
timestamp: 2026-12-09T00:00:00Z
---

# Makine

Hostinger KVM 2: 2 vCPU, 8 GB RAM, 100 GB NVMe. Bu iş yükü için fazlasıyla yeterli. Dosya deposu için 20 GB kota ayrılır.

# Adımlar

1. **OS**: hPanel'den Ubuntu 24.04 LTS (plain, panelsiz) kur.
2. **SSH anahtarı**: hPanel'e public key ekle. Root ile ilk girişi yap.
3. **Kullanıcı**: `deploy` kullanıcısı aç, sudo ver, anahtarı kopyala.
4. **SSH sertleştirme**: `PasswordAuthentication no`, `PermitRootLogin no`. Servisi yeniden başlat. Kapatmadan önce ikinci bir oturumda `deploy` ile girişi test et.
5. **Güncelleme**: `apt update && apt full-upgrade`, `unattended-upgrades` aç.
6. **Firewall**: `ufw allow 22,80,443/tcp`, `ufw enable`. Hostinger hPanel firewall'unda da aynı kuralları tanımla.
7. **fail2ban**: sshd jail ile kur.
8. **Docker**: resmi apt deposundan Docker Engine ve Compose plugin kur. `deploy` kullanıcısını `docker` grubuna ekle.
9. **Adres**: `mcp.<ip-tireli>.sslip.io` adının VPS IP'sine çözüldüğünü kontrol et. Bkz. [Ağ Erişimi](/infra/network-access.md).
10. **Dizin**: `/opt/ainegmcp` (compose, `.env`, `data/`, `data/files/`, `backup/`).
11. **Swap**: 2 GB swap dosyası (güvenlik payı).
12. **Saat**: `timedatectl set-timezone UTC`. Uygulama UTC yazar.

# Doğrulama

* `ssh deploy@<ip>` şifresiz çalışır, root girişi reddedilir.
* `docker run --rm hello-world` çalışır.
* `dig +short mcp.<ip-tireli>.sslip.io` VPS IP'sini döner.

Sonraki adım: [Deploy](/infra/deployment.md).
