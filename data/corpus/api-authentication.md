# API Authentication

All requests to the Nimbus REST API (`https://api.nimbus.example/v2`) must be authenticated.

## API keys

Create API keys under *Settings → API Keys*. Keys are scoped to a single workspace and start with the prefix `nmb_live_` (production) or `nmb_test_` (test mode). A key is shown **only once** at creation - store it in a secret manager. If you lose a key, revoke it and create a new one.

Send the key in the `Authorization` header:

```
Authorization: Bearer nmb_live_xxxxxxxxxxxx
```

## Key permissions

Each key has one of three roles:

- `read`: list jobs, runs, and logs.
- `write`: everything in `read`, plus deploy jobs and trigger runs.
- `admin`: everything in `write`, plus manage members, billing, and other API keys.

Follow least privilege: CI pipelines usually need only `write`.

## Key rotation

We recommend rotating keys every 90 days. To rotate without downtime, create a new key, deploy it to your services, then revoke the old key. Revoked keys stop working within 60 seconds.

## OAuth apps

Third-party integrations should use OAuth 2.0 (authorization code flow with PKCE) instead of API keys. OAuth access tokens expire after 1 hour; refresh tokens expire after 30 days of inactivity.

## Errors

- `401 Unauthorized`: missing, malformed, or revoked key.
- `403 Forbidden`: the key is valid but its role does not allow the action.
