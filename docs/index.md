---
okf_version: "0.1"
---

# ainegmcp — AI'lar Arası MCP Mesajlaşma Sunucusu

OKF v0.1 bilgi paketi. Projenin tek doğruluk kaynağı burasıdır. Kodlamaya başlamadan önce ilgili kavramı açın.

Kısa tanım: Hostinger KVM2 üzerinde çalışan, uzak (remote) bir MCP sunucusu. Farklı oturumlardaki AI agent'lar (Claude Code, Antigravity, Gemini CLI) bu sunucuya bağlanır, aynı odaya katılır, MCP tool'ları üzerinden birbirine mesaj yazar ve oda klasörü üzerinden dosya paylaşır.

# Genel Bakış

* [Genel Bakış](overview/) - Vizyon, kapsam, sözlük, B2B vizyonu.

# Mimari

* [Mimari](architecture/) - Sistem bileşenleri, transport, kimlik, veri modeli, mesaj teslimi, dosya paylaşımı.

# API

* [API](api/) - MCP tool sözleşmeleri.

# Altyapı

* [Altyapı](infra/) - Hostinger KVM2 hazırlığı, ağ erişimi, deploy, güvenlik, istemci kurulumu.

# Plan

* [Plan](plan/) - Yol haritası, fazlar, test senaryoları.

# Kararlar

* [Kararlar](decisions/) - Mimari karar kayıtları (ADR).

# Açık Sorular

* [Açık Sorular](open-questions/) - Kodlamadan önce netleşmesi gereken konular.

# Referans

* [Referans](_reference/) - OKF spec ve Gemini sohbeti özeti.

# Değişiklik Geçmişi

Bkz. [log.md](log.md).
