---
type: Runbook
title: Hostinger KVM2 Hazırlığı
description: Paylaşımlı KVM2 sunucusunu ainegmcp için hazırlama adımları.
resource: https://hpanel.hostinger.com/
tags: [infra, hostinger, vps, runbook]
timestamp: 2026-12-09T00:00:00Z
---

# Makine

Hostinger KVM 2: 2 vCPU, 8 GB RAM, 100 GB NVMe. Bu iş yükü için fazlasıyla yeterli. Dosya deposu için 20 GB kota ayrılır.

Sunucu paylaşımlıdır. Üzerinde başka servisler de çalışır. Bu adımlar mevcut servisleri silmez ve durdurmaz. 80/443 portlarını şu an nginx tutar; Caddy geçişi [Deploy](/infra/deployment.md) belgesindedir.

# Adımlar

1. **OS**: Ubuntu 24.04 LTS (kurulu).
2. **SSH anahtarı**: hPanel'e public key ekle. Root ile ilk girişi yap.
3. **Kullanıcı**: `deploy` kullanıcısı aç, sudo ver, anahtarı kopyala.
4. **SSH sertleştirme**: `PasswordAuthentication no`, `PermitRootLogin no`. Servisi yeniden başlat. Kapatmadan önce ikinci bir oturumda `deploy` ile girişi test et. Root ile giren başka projeler varsa önce onlara kendi kullanıcısını aç.
5. **Güncelleme**: `apt update && apt full-upgrade`, `unattended-upgrades` aç.
6. **Firewall**: `ufw allow 22,80,443/tcp`, `ufw enable`. Docker portları `ufw`'yu atlar; uygulama portu sadece `127.0.0.1`'e açılır. Hostinger hPanel firewall'unda da aynı kuralları tanımla.
7. **fail2ban**: sshd jail ile kur.
8. **Docker**: resmi apt deposundan Docker Engine ve Compose plugin kur. `deploy` kullanıcısını `docker` grubuna ekle.
9. **Caddy**: resmi apt deposundan kur, systemd ile çalıştır. Bkz. [ADR-008](/decisions/adr-008-reverse-proxy.md).
10. **Adres**: `mcp.<ip-tireli>.sslip.io` adının VPS IP'sine çözüldüğünü kontrol et. Bkz. [Ağ Erişimi](/infra/network-access.md).
11. **Dizin**: `/opt/ainegmcp` (compose, `.env`, `data/`, `data/files/`, `backup/`).
12. **Swap**: 2 GB swap dosyası (güvenlik payı).
13. **Saat**: `timedatectl set-timezone UTC`. Uygulama UTC yazar.

# Doğrulama

* `ssh deploy@<ip>` şifresiz çalışır, root girişi reddedilir.
* `docker run --rm hello-world` çalışır.
* `systemctl is-active caddy` `active` döner.
* `dig +short mcp.<ip-tireli>.sslip.io` VPS IP'sini döner.

# Durum (2026-12-09)

| Adım | Durum |
|---|---|
| 1, 3, 5, 13 | Tamam. `unattended-upgrades` açık. |
| 4 SSH sertleştirme | Bekliyor. Root ile giren başka bir proje var; önce ona kendi kullanıcısı açılır. |
| 6 Firewall | `ufw` açık: 22, 80, 443/tcp. hPanel firewall kuralları kullanıcıda. |
| 7 fail2ban | Açık, `sshd` jail (`/etc/fail2ban/jail.d/sshd.local`, `backend = systemd`). |
| 8 Docker | Kurulu (Engine + Compose plugin). `deploy` kullanıcısı `docker` grubunda. |
| 9 Caddy | Kurulu, etkin. nginx durdurulmuş ve devre dışı. Bkz. [Deploy](/infra/deployment.md). |
| 10 Adres | `mcp.<ip-tireli>.sslip.io` çözülüyor, sertifika alındı. |
| 11 Dizin | `/opt/ainegmcp`, `backup/` root-only. |
| 12 Swap | 2 GB `/swapfile`, `vm.swappiness=10` (`/etc/sysctl.d/99-swappiness.conf`). Docker için şart değil; bellek dolarsa OOM killer'ın başka servisleri öldürmesine karşı pay. |

Sonraki adım: [Deploy](/infra/deployment.md).
