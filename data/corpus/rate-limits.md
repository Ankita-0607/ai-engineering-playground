# Rate Limits

The Nimbus API limits requests per API key to protect platform stability.

| Plan | Requests per minute | Burst |
|---|---|---|
| Free | 60 | 10 |
| Pro | 600 | 100 |
| Enterprise | 6,000 (configurable) | 1,000 |

## Rate limit headers

Every response includes:

- `X-RateLimit-Limit`: your per-minute limit.
- `X-RateLimit-Remaining`: requests left in the current window.
- `X-RateLimit-Reset`: Unix timestamp when the window resets.

## When you exceed the limit

The API returns **HTTP 429 Too Many Requests** with a `Retry-After` header (in seconds). Clients should wait at least that long and retry with exponential backoff and jitter. Repeatedly ignoring `Retry-After` can lead to a temporary 15-minute block of the key.

## Triggering runs at scale

Triggering runs is limited separately: at most **100 run triggers per second per project**. For bulk workloads, use the batch endpoint `POST /v2/runs/batch`, which accepts up to 500 runs per request and counts as a single API request.
