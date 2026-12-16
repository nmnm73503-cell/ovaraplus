# Ovara+ Foundation Plan

Status: planning. Nothing here is built yet.
Scope: identity, domain, hosting, TLS, email, payments, backups, takedown risk.

---

## 0. What "100%" actually means

Three different claims get confused. Separate them:

| Claim | Achievable? | Why |
|---|---|---|
| Site never goes down | **No** | Any clearnet host can be pressured. You can only make downtime short and survivable. |
| Operator never identified | **Mostly** | Achievable if no layer links to your legal identity. One slip ends it. |
| Payments untraceable | **No** | Visa rails are regulated. The card leg is always traceable to *someone*. |

The real goal is narrower and reachable: **the site survives takedown attempts, and nothing links the site to you.**

`ovaraplus.com` must stay reachable, so it stays on clearnet. That means it is *findable*. Untraceability applies to **you**, not to the site.

---

## 1. The never-known core

Your 15-section document is a menu, not a plan. For an IPTV site, most of it is noise. Six things must never be known. Everything else can leak and the site still survives.

### Keep — the six

| # | Secret | Why it is fatal if known |
|---|---|---|
| 1 | Your legal identity | Everything else is re-derivable from it |
| 2 | Origin IP of the VPS | Direct DMCA/host pressure, DDoS, SSH brute force |
| 3 | Admin access path | Full takeover, DB exfiltration, customer list |
| 4 | Receiving wallet | Chain analysis links revenue to an exchange KYC record |
| 5 | The mailbox behind OTP | Password resets, account recovery, provider notices |
| 6 | Backup location | Destroy the backups, destroy the recovery |

### Drop — for now

From your document, these do not move the needle for this threat model:

- **§1 network hiding** — VPN/Tor for *your* browsing only. Does not protect the server.
- **§2 obfuscation** — Cloudflare Tunnel, domain fronting. Nice-to-have, not foundational.
- **§4 browser fingerprint** — matters only for admin sessions. One hardened profile, done.
- **§6 devices/OS** — Qubes/Tails is overkill. Full-disk encryption + separate OS user is enough.
- **§10 physical** — cybercafés, Faraday bags. Later.
- **§11 grey-area content** — already solved by MovieBox/IPTV-org. Not a hiding problem.
- **§12 jurisdiction** — shell companies and e-residency cost money and add paperwork. Phase 2.
- **§13 erasure** — irrelevant, you want to be *found*.
- **§14 paranoid stacks** — pick one row, not all.

### Keep from the document, but only these

- **§3 DNS hygiene** — DoH on your own machine, kill switch, leak tests. Cheap, do it.
- **§5 compartmentalization** — one persona, one email, one browser profile, one wallet. Never cross them.
- **§7 encryption** — LUKS2 on the laptop, age/GPG on backups, steel seed backup.
- **§8 comms** — PGP key for the canary, hardware key for registrar and host logins.
- **§9 money** — XMR to pay for hosting, BTC/XMR to receive, sweep to cold storage.

---

## 2. Layer 1 — Identity

One persona. Never a second one, never a crossover.

- Dedicated email on a **custom domain**, not Gmail. Catch-all so each service gets a unique address (`ovara-hetzner@`, `ovara-registrar@`). A leak in one provider reveals only that one address.
- Registrar, host, DNS, and mail accounts each get a **different** alias from that catch-all.
- **Hardware key** (two, one offsite) on registrar, host, DNS, and mail. TOTP as fallback only.
- Never log into any of it from your home IP without a VPN. Never from a phone with the SIM in.
- Pay for everything in **XMR** where accepted. Where not, a virtual card in the persona name.
- Strip EXIF from anything you publish. `mat2` before upload.

---

## 3. Layer 2 — Domain (the weakest link)

`ovaraplus.com` is the single most seizable asset you own. A `.com` resolves through Verisign → registrar → ICANN. A UDRP complaint or a registrar abuse ticket can take it. **Assume it will be taken at some point and design so that losing it is survivable.**

### Hardening

- Registrar: one with a documented record of resisting complaints. Not a reseller.
- **Registrar-lock** on, **WHOIS privacy** on, **DNSSEC** on.
- Prepay **5+ years**. Auto-renew on a card that will not expire.
- Hardware key on the registrar account. No SMS 2FA.
- **DNS at a different company than the registrar.** Registrar suspension then does not kill resolution instantly.
- Wildcard TLS cert so CT logs expose one entry, not every subdomain.

### Survival layer — build this before launch

- **Onion mirror** published from day one, address in the footer and in the app.
- **IP-literal access** with a cert containing the IP as a SAN. Works with DNS fully dead.
- **Signed canary**: PGP-signed statement, re-issued weekly, listing current mirrors. Published on the onion and on two neutral paste sites.
- **Two fallback domains** registered now, warmed now, pointing at the same origin. Not parked — serving.
- A **mirror list** file, PGP-signed, hosted on the onion and on the fallbacks.

If the domain dies, customers follow the canary. That is the whole point.

---

## 4. Layer 3 — Hosting and origin

Current: one VPS at **InterServer (US)**, Docker, nginx, `127.0.0.1:8768`.

**Jurisdiction reality check.** InterServer is US-based, so the DMCA is the dominant risk and a US court can reach the host directly. Iceland (Orange Website) would be better on paper, but the decision is made: stay on InterServer and compensate with the measures below rather than migrate now. What US hosting costs you:

- A DMCA notice can be actioned by the host without a court order. Assume it will be.
- The host holds your billing identity. Pay with a card in a name you are willing to have found, or move to crypto billing if InterServer offers it.
- Subpoena reach is easy. Anything the box knows, a US court can read. This is why the box must hold no plaintext secrets beyond what it needs to serve.

**Single-VPS constraint.** No second box. Consequences, accepted:

- Backups cannot go to a second server. They go **cold offline only** (encrypted, removable media, rotated). This is slower to restore and must be rehearsed harder.
- The onion mirror shares this box. A host takedown kills clearnet and onion at the same instant, so the onion is a *privacy* mirror, not a *failover* mirror. Real failover needs a second provider eventually.
- No staging environment. Test on the box with a copied database, never against the live one.

Changes:

- **Origin IP hidden** behind a proxy for the clearnet hostname. The A record points at the proxy, not the VPS. This is now more important, not less: it is the only thing that stops a DMCA notice from being served straight to InterServer.
- **SSH**: key-only, no password, non-default port, `fail2ban`, root login off. Admin SSH only over Tor or the VPN.
- **Firewall**: 80/443 public. 22 only from the VPN/Tor. Nothing else.
- **Onion service** (v3) with client authorization for the admin panel. Admin never touches the clearnet admin route.
- **Docker**: containers on an internal network, only nginx published. Already true — keep it.

---

## 5. Layer 4 — TLS and DNS

- **DNS-01 challenge**, not HTTP-01. Works with port 80 closed and behind Tor.
- Wildcard cert only.
- Renewal must be monitored — an expired cert is a self-inflicted outage. Alert at 21 days.
- Authoritative DNS self-hosted on the primary plus a secondary elsewhere, with NS glue at the registrar. Removes the DNS provider as a takedown target.

---

## 6. Layer 5 — Email and OTP de-linking

**Current state (2026-12-16):** the mailbox is `support@ovaraplus.com` on Namecheap Private Email, MX and SPF moved there, and the app sends **from that mailbox** over `mail.privateemail.com:465` (SSL) using a Private Email app password. Google is out of the mail path entirely: delivered mail shows `From: support@ovaraplus.com`, `Return-Path: <support@ovaraplus.com>`, `dkim=pass header.s=privateemail` and `spf=pass`, so DMARC passes. The local Postfix fallback was also repointed at Private Email, so even `switch-mail-relay.sh local` no longer touches Google. Google is out of the DNS path too (VPS resolvers are Cloudflare/Quad9). The address is the public contact (`OVARA_SUPPORT_EMAIL`), shown in the footer and set as `Reply-To`, and the BTCPay admin account was moved onto it and marked confirmed. DMARC and the fallback DKIM record are published — see `docs/DNS-RECORDS.md`. The Gmail account survives only as a recovery address for the Namecheap login.

Options, ranked:

1. **Send from the Private Email mailbox** — already provisioned, no Google anywhere in the path. **This is the target state.**
2. **Self-hosted MTA** (Mailcow) on the VPS. Full control, but IP reputation and deliverability are painful.
3. **Keep the Gmail relay** as a documented fallback only — currently unused; the `local` fallback now relays through Private Email.

Regardless of choice:

- ~~Make SMTP host/port/user configurable~~ — **done.** `OVARA_SMTP_HOST`, `OVARA_SMTP_PORT`, `OVARA_SMTP_SECURITY`, `OVARA_SMTP_FROM`. Defaults now point at Private Email.
- SPF, DKIM, DMARC on the sending domain.
- **TOTP for admin login.** Email OTP is a weak second factor; do not rely on it for admin.
- Never send from the same address that receives provider notices.

---

## 7. Layer 6 — Payments

NardoPay is gone. The card front is now **PayGate.to**: no account, no signup, no KYB, no API key. Cards, Apple Pay, Google Pay, PayPal, Cash App and bank transfer are all offered, and every payment settles as USDC on Polygon straight to our own `0x` wallet — PayGate never holds a balance for us. It is still a third party in the path, so treat it as a convenience rail, not the core, but there is no account to freeze and no company paperwork to file.

The checkout is served on `pay.ovaraplus.com`, our own subdomain, proxied to the PayGate endpoint, so the payer never sees `paygate.to`. Card payouts arrive as USDC, not BTC; the $2 weekly plan is below the Polygon→BTC swap minimum, so small payments accumulate and are swapped in batches.

Add, in this order:

1. **BTCPay Server**, self-hosted. Direct BTC + Lightning + XMR. No custodian, no KYC, keys local. This is the rail that cannot be frozen. With one VPS it runs on the same box — acceptable, because BTCPay holds keys, not funds, and the wallet is a watch-only xpub with signing on your own device.
2. **Sweep** to cold storage on a schedule. Never let a balance sit on a hot wallet.
3. **Fresh receive address per order.** No address reuse — reuse is what makes chain analysis cheap.
4. **PayGate.to** stays for customers who only have a card. Some of its providers may still ask the payer for a quick ID check; that is the payer's KYC, not ours, and it is unavoidable on any card rail.
5. **NOWPayments** stays in the code as a dormant second card rail, off by default. It needs an account and KYB, so it is only worth switching on if PayGate ever fails.

---

## 8. Layer 7 — Backups and disaster recovery

3-2-1, encrypted, and **rehearsed**.

- Nightly `sqlite3 .backup` (not a file copy — WAL is live), then `age` encrypt, then push offsite.
- **Cold offline media only** (no second VPS). Two rotating encrypted disks, one always off-site in a different building.
- Cold copy monthly, kept offline. Steel backup of any seed material.
- **Restore drill quarterly.** An untested backup is a guess.
- Keep the compose file, nginx config, and `.env` template in the backup set — a DB alone cannot rebuild the site.
- **Dead-man document**: how to rebuild from zero, written for someone who is not you.

### 8a. Owner's PC — measured 2026-12-16

The laptop is the weakest link in the whole build and it was never checked until now.

| Item | Measured state | Verdict |
|---|---|---|
| Root disk `/dev/nvme0n1p2` | plain `ext4`, **not encrypted** | **critical** |
| Swap | 4 GB `/swapfile` on that same plain root | **critical** |
| Home directory | 91 GB plaintext | critical, same fix |
| Backup disk `/dev/sda1` | 931 GB `exfat`, 122 GB in `.Trash-1000` | empty trash, then LUKS |
| USB stick `/dev/sdb1` | 3.7 GB, whole disk is an ISO9660 image | reformat before key setup |

Every secret produced so far — `.env.vps`, the SSH keys, the repo, the backup passphrase — sits on an unencrypted partition. Pulling the NVMe out of the laptop reads all of it. Full-disk LUKS2 + Argon2id is now a prerequisite, not a nice-to-have, and it must happen **before** the drives are filled with real data.

The ordered laptop checklist lives in `~/Desktop/hello.txt` under `OWNER'S PC ENCRYPTION`.

---

## 9. Takedown risk register

Ranked by likelihood, not severity.

| # | Risk | Likelihood | Mitigation |
|---|---|---|---|
| 1 | Registrar suspension / UDRP | High | Lock, privacy, prepay, fallback domains, canary |
| 2 | Host DMCA suspension (US host) | **High** | Proxy-hide origin, onion mirror, rehearsed cold restore |
| 3 | Card processor freeze or exit | Medium | BTCPay as parallel rail |
| 4 | DNS provider suspension | Medium | Self-hosted authoritative DNS |
| 5 | Gmail lockout breaks signup/reset | Medium | Own-domain mail, TOTP for admin |
| 6 | VPS compromise via SSH | Medium | Key-only, Tor-only admin, fail2ban |
| 7 | Cert expiry outage | Medium | DNS-01, 21-day alert |
| 8 | Single-VPS hardware failure | Medium | Cold encrypted backups, tested restore |
| 9 | Your own OPSEC slip | **High** | One persona, VPN always, EXIF strip |
| 10 | Upstream source death (MovieBox, IPTV-org) | Medium | Multiple sources, cached catalog |
| 11 | Laptop seized or stolen | **High** | Full-disk LUKS2 — **currently absent** |

Row 9 is the one that actually gets people. Everything above it is recoverable. Row 11 is worse than row 9 because it is not a slip, it is a single physical event that hands over every secret at once.

---

## 10. Build order

Highest leverage, least reversible first. Status is tracked here so the plan stays honest.

| # | Step | Status |
|---|---|---|
| 1 | Persona email on own domain + hardware keys | not started |
| 2 | Registrar hardening + fallback domains + DNSSEC | not started |
| 3 | SSH lockdown + onion mirror (same box) | not started |
| 4 | DNS-01 wildcard TLS, self-hosted authoritative DNS | not started |
| 5 | SMTP de-Googling + TOTP for admin | **SMTP done in code**, TOTP not started |
| 6 | BTCPay rail + sweep schedule | **rail done in code**, server not deployed |
| 7 | Backup automation + first restore drill | **done and rehearsed** — see `docs/BACKUPS.md` |
| 8 | Canary + mirror list + dead-man doc | not started |
| 9 | Owner's PC full-disk encryption + encrypted swap | **not started — critical** |

Step 6 note: the code is written and tested, but it is inert until `OVARA_BTCPAY_URL` and friends are set. With no URL the Bitcoin button does not render, so shipping this is safe.

**Verified 2026-12-16:** the live site at `ovaraplus.com` returns 404 on both `/api/payments/btcpay/checkout` and `/api/webhooks/btcpay`, and no `btcpay.`/`pay.`/`btc.` subdomain resolves. The deployed build predates the rail. No BTCPay server exists and no wallet has been created — the rail is code only.

---

## 11. Open decisions

- Encryption spec — still owed by you
- Jurisdiction and whether a registered entity is wanted
- Whether the card rail stays at all, or BTCPay becomes primary
- Whether a second VPS is ever added (currently: no)
- Which privacy mail provider, if any, replaces Gmail before global launch
