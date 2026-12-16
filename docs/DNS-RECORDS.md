# DNS records to add at Namecheap

Current state (verified 2026-12-16):

| Record | Value | Who set it |
|--------|-------|-----------|
| MX | `mx1.privateemail.com` / `mx2.privateemail.com` (10) | Private Email |
| TXT `@` | `v=spf1 include:spf.privateemail.com ~all` | Private Email |
| TXT `privateemail._domainkey` | Private Email's DKIM key | Private Email |
| TXT `mail._domainkey` | published 2026-12-16 | ours, Postfix fallback |
| TXT `_dmarc` | published 2026-12-16 | ours |

Mail is hosted at Private Email (`support@ovaraplus.com`) and the app now sends
**from that same mailbox** over `mail.privateemail.com:465`. Google is out of the
path, so SPF already matches the sender and needs no edit.

## 1. SPF — already correct, do not touch

```
v=spf1 include:spf.privateemail.com ~all
```

Only add `include:_spf.google.com` if you deliberately fall back to the Gmail
relay (`scripts/switch-mail-relay.sh gmail`). Never have two SPF records.

## 2. DKIM — Private Email signs for us

Private Email signs outbound mail with its own `privateemail` selector, which is
already published. Nothing to add for the normal path.

The `mail._domainkey` record below is **only** needed if you relay through our own
Postfix on the VPS (`scripts/switch-mail-relay.sh local`). It is published and
verified against the private key, so that fallback stays usable. Postfix itself
now relays through Private Email, so even the fallback no longer touches Google.

| Type | Host | Value | TTL |
|------|------|-------|-----|
| TXT | `mail._domainkey` | see below | Automatic |

```
v=DKIM1; k=rsa; p=MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAsPyGpAZORzXrvHxOT1gtUo07gH9P4GRkqThLbSE/C56JcSJGGQsCKpY/Egl3g25m1NzyI1lUu3arlJi5H5uKMH6wdjdmB9j2LmNGkVcVd+D+RfIfE6eNNCxEPgNvAsoO/fs0pEwgYOx4ROTawDftg3Lh/c64K/vGxJSdMTPu63RVqllpHKlnisxVBqD1MITEPUd97g7O5MCVlvlVshuezGwwBiRXNaj5CctjFbEbvrphovUfznvNWxj7boMgdn/k4AcvVql2stZNxMpqfGRJVeADE93IFq3HeRROMG9++HfmFmTpUJonQX5qiDjTIbQbkYUbJgrWS7HEfmsrSD2siQIDAQAB
```

Namecheap sometimes splits long TXT values. If the panel refuses it, use the
"split into chunks" option or add it as two adjacent quoted strings.

## 3. DMARC — reporting and policy

| Type | Host | Value | TTL |
|------|------|-------|-----|
| TXT | `_dmarc` | `v=DMARC1; p=none; rua=mailto:support@ovaraplus.com; adkim=r; aspf=r` | Automatic |

Published 2026-12-16 and verified resolving on the authoritative nameservers.
Start at `p=none` so nothing is rejected while we tune. Move to `p=quarantine`
after a week of clean reports.

## 4. Verify before trusting it

After the records propagate (5–30 min):

```
dig +short TXT _dmarc.ovaraplus.com
dig +short TXT mail._domainkey.ovaraplus.com
dig +short TXT ovaraplus.com
```

Then send a test registration and confirm the delivered message shows
`dkim=pass` and `spf=pass`.

Verified 2026-12-16: `dkim=pass header.s=privateemail`, `spf=pass`, both aligned
to `ovaraplus.com`, `From: support@ovaraplus.com`. DMARC therefore passes.

## Why sending from the mailbox matters

Gmail's SMTP always rewrites `From` to the authenticated Google account, so the
Gmail address leaks in every message. Sending from `support@ovaraplus.com` over
Private Email keeps `From` on our own domain, is SPF-aligned, and is DKIM-signed
by the provider. No Google account is involved.

## Still to do

- Ask InterServer for a forward-confirmed PTR on `162.35.117.56`.
- Consider DNSSEC at Namecheap once the records settle.

## 5. Checkout subdomain

| Type | Host | Value | TTL |
|------|------|-------|-----|
| A | `pay` | `162.35.117.56` | Automatic |

`pay.ovaraplus.com` is the hosted card checkout. It is an A record to this VPS and
an nginx vhost (`/etc/nginx/sites-available/pay.ovaraplus.com`) that proxies to the
dedicated PayGate endpoint, so the payer never sees `paygate.to`. Its certificate is
issued by certbot webroot and renews on the same schedule as the apex.

Added 2026-12-16 and verified resolving on the authoritative nameservers.
