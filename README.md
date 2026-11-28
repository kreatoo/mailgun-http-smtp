# mailgun-http-smtp

Minimal SMTP-to-Mailgun-HTTP relay for Kanidm's `kanidm-mail-sender`.

The cluster cannot reach Mailgun's SMTP ports, but it can reach the Mailgun
HTTPS API. Kanidm only speaks SMTP, so this relay accepts authenticated SMTP
over implicit TLS and submits the message through Mailgun's HTTP API.

## Image

CI publishes a multi-arch image to:

```text
ghcr.io/kreatoo/mailgun-http-smtp:latest
```

## Environment

Required:

- `MAILGUN_API_KEY` — Mailgun private API key.
- `RELAY_SMTP_USER` — SMTP username Kanidm authenticates with.
- `RELAY_SMTP_PASSWORD` — SMTP password Kanidm authenticates with.
- `RELAY_TLS_CERT` — path to server certificate PEM.
- `RELAY_TLS_KEY` — path to server key PEM.

Optional:

- `MAILGUN_DOMAIN` (default `src.krea.to`)
- `MAILGUN_API_BASES` (default `https://api.eu.mailgun.net/v3,https://api.mailgun.net/v3`)
- `MAIL_FROM_OVERRIDE` — force a specific From address.
- `BIND_HOST` (default `0.0.0.0`)
- `BIND_PORT` (default `465`)
- `MAILGUN_TIMEOUT_SECONDS` (default `20`)
- `LOG_LEVEL` (default `INFO`)

The relay tries each configured Mailgun API base in order. That removes the
need to know whether the domain is in Mailgun's US or EU region.

## Delivery semantics

- SMTP `250` is returned only after Mailgun returns HTTP `2xx`.
- Mailgun `4xx` is returned as SMTP `550` (permanent).
- Mailgun `5xx`, `429`, or network errors are returned as SMTP `451` so Kanidm
  retries later via its own message queue.

## Security

- Implicit TLS only; plaintext SMTP is not served.
- SMTP AUTH is required; the relay is not an open relay.
- Secrets are supplied at runtime; none are baked into the image.
