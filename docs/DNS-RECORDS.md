# DNS records to add at Namecheap

Current state (verified 2026-12-16):

| Record | Value | Who set it |
|--------|-------|-----------|
| MX | `mx1.privateemail.com` / `mx2.privateemail.com` (10) | Private Email |
| TXT `@` | `v=spf1 include:spf.privateemail.com ~all` | Private Email |
| TXT `privateemail._domainkey` | Private Email's DKIM key | Private Email |
| TXT `mail._domainkey` | **missing** | ours, must be added |
| TXT `_dmarc` | **missing** | ours, must be added |

Mail is now hosted at Private Email (`support@ovaraplus.com`), but the app still
**sends** through Gmail's relay. That mismatch is the problem: SPF authorises
Private Email's servers, not Gmail's, so our outbound mail is not SPF-aligned.

Two records fix it. Add them in Namecheap → Domain List → ovaraplus.com →
Advanced DNS. Type is **TXT Record** for both. Host is relative.

## 1. SPF — edit the existing record

**Edit** the TXT record on `@` (do not add a second one — two SPF records break
SPF entirely):

```
v=spf1 include:spf.privateemail.com include:_spf.google.com ~all
```

`spf.privateemail.com` keeps Private Email's webmail working.
`_spf.google.com` authorises the Gmail relay the app sends through.

## 2. DKIM — required

| Type | Host | Value | TTL |
|------|------|-------|-----|
| TXT | `mail._domainkey` | see below | Automatic |

This is our own OpenDKIM key on the VPS, a different selector from Private
Email's `privateemail` one, so the two coexist.

```
v=DKIM1; k=rsa; p=MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAsPyGpAZORzXrvHxOT1gtUo07gH9P4GRkqThLbSE/C56JcSJGGQsCKpY/Egl3g25m1NzyI1lUu3arlJi5H5uKMH6wdjdmB9j2LmNGkVcVd+D+RfIfE6eNNCxEPgNvAsoO/fs0pEwgYOx4ROTawDftg3Lh/c64K/vGxJSdMTPu63RVqllpHKlnisxVBqD1MITEPUd97g7O5MCVlvlVshuezGwwBiRXNaj5CctjFbEbvrphovUfznvNWxj7boMgdn/k4AcvVql2stZNxMpqfGRJVeADE93IFq3HeRROMG9++HfmFmTpUJonQX5qiDjTIbQbkYUbJgrWS7HEfmsrSD2siQIDAQAB
```

Namecheap sometimes splits long TXT values. If the panel refuses it, use the
"split into chunks" option or add it as two adjacent quoted strings.

## 3. DMARC — reporting and policy

| Type | Host | Value | TTL |
|------|------|-------|-----|
| TXT | `_dmarc` | `v=DMARC1; p=none; rua=mailto:support@ovaraplus.com; adkim=r; aspf=r` | Automatic |

Start at `p=none` so nothing is rejected while we tune. Move to `p=quarantine`
after a week of clean reports.

## 4. Verify before trusting it

After the records propagate (5–30 min):

```
dig +short TXT mail._domainkey.ovaraplus.com
dig +short TXT _dmarc.ovaraplus.com
dig +short TXT ovaraplus.com
```

All three must return the values above. Then send a test registration and
confirm the delivered message shows `dkim=pass` and `spf=pass`.

If it bounces, run `scripts/switch-mail-relay.sh gmail` to fall back to direct
Gmail while you debug.

## Why the relay matters

Gmail's SMTP always rewrites `From` to the authenticated account. Relaying
through our own Postfix keeps `From: no-reply@ovaraplus.com`; Gmail only shows
up in `Return-Path`, which most clients hide. DKIM signed by `ovaraplus.com`
is what makes Gmail accept it.

## Still to do

- Private Email SMTP credentials for `support@ovaraplus.com` are not yet in the
  env. Once they are, `scripts/switch-mail-relay.sh privateemail` sends straight
  from the mailbox and the Gmail relay becomes a fallback only.
- Ask InterServer for a forward-confirmed PTR on `162.35.117.56`.
