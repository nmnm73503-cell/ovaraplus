# DNS records to add at Namecheap

These three records do two jobs:

1. Stop Gmail rejecting our mail (DKIM must validate).
2. Let us send as `no-reply@ovaraplus.com` through our own Postfix, so the
   Gmail address stops appearing in `From` and `Return-Path`.

Add them in Namecheap → Domain List → ovaraplus.com → Advanced DNS.
Type is **TXT Record** for all three. Host is relative (no domain suffix).

## 1. DKIM — required

| Type | Host | Value | TTL |
|------|------|-------|-----|
| TXT | `mail._domainkey` | see below | Automatic |

The value is one long string. Paste it exactly, including `v=DKIM1`:

```
v=DKIM1; k=rsa; p=MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAsPyGpAZORzXrvHxOT1gtUo07gH9P4GRkqThLbSE/C56JcSJGGQsCKpY/Egl3g25m1NzyI1lUu3arlJi5H5uKMH6wdjdmB9j2LmNGkVcVd+D+RfIfE6eNNCxEPgNvAsoO/fs0pEwgYOx4ROTawDftg3Lh/c64K/vGxJSdMTPu63RVqllpHKlnisxVBqD1MITEPUd97g7O5MCVlvlVshuezGwwBiRXNaj5CctjFbEbvrphovUfznvNWxj7boMgdn/k4AcvVql2stZNxMpqfGRJVeADE93IFq3HeRROMG9++HfmFmTpUJonQX5qiDjTIbQbkYUbJgrWS7HEfmsrSD2siQIDAQAB
```

Namecheap sometimes splits long TXT values. If the panel refuses it, use the
"split into chunks" option or add it as two adjacent quoted strings.

## 2. SPF — replace the existing record

There is already a TXT record on `@` with
`v=spf1 include:spf.efwd.registrar-servers.com ~all`.
**Edit it** (do not add a second SPF record — two SPF records break SPF):

```
v=spf1 include:spf.efwd.registrar-servers.com include:_spf.google.com ~all
```

`_spf.google.com` authorises Gmail, which we still use as the smarthost.

## 3. DMARC — reporting and policy

| Type | Host | Value | TTL |
|------|------|-------|-----|
| TXT | `_dmarc` | `v=DMARC1; p=none; rua=mailto:dmarc@ovaraplus.com; adkim=r; aspf=r` | Automatic |

Start at `p=none` so nothing is rejected while we tune. Move to `p=quarantine`
after a week of clean reports.

## 4. Verify before switching

From the VPS, after the records propagate (5–30 min):

```
dig +short TXT mail._domainkey.ovaraplus.com
dig +short TXT _dmarc.ovaraplus.com
dig +short TXT ovaraplus.com
```

All three must return the values above. Then run `scripts/switch-mail-relay.sh local`
and send a test registration. The delivered message must show
`From: no-reply@ovaraplus.com` and `dkim=pass`.

If it bounces, run `scripts/switch-mail-relay.sh gmail` to go back.

## Why this hides the Gmail address

Gmail's SMTP always rewrites `From` to the authenticated account. Relaying
through our own Postfix keeps `From: no-reply@ovaraplus.com`; Gmail only shows
up in `Return-Path`, which most clients hide. DKIM signed by `ovaraplus.com`
is what makes Gmail accept it.
