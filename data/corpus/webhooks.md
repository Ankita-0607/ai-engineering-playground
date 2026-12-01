# Webhooks

Nimbus can send webhooks when runs change state, and can start runs from incoming webhooks.

## Outgoing webhooks (run events)

Configure endpoints under *Project → Settings → Webhooks*. Available events: `run.started`, `run.succeeded`, `run.failed`, `run.timed_out`.

### Signature verification

Every webhook includes an `X-Nimbus-Signature` header: an HMAC-SHA256 of the raw request body using your endpoint's signing secret. Always verify the signature and reject requests whose `X-Nimbus-Timestamp` is more than **5 minutes** old to prevent replay attacks.

### Retries

If your endpoint does not return a 2xx status within **10 seconds**, Nimbus retries with exponential backoff up to **8 times over 24 hours**. After the final failure, the endpoint is marked `failing`, and after 3 consecutive days of failures it is automatically disabled. You can replay any event from the dashboard for up to 7 days.

## Incoming webhooks (triggers)

Each job can expose a unique trigger URL. Requests to it start a run with the request body available as the `payload` input. Trigger URLs contain a secret token; treat them like passwords and rotate them if exposed (*Job → Triggers → Rotate URL*).

## Payload size

Outgoing and incoming webhook payloads are limited to **256 KB**. Larger payloads are rejected with `413 Payload Too Large`.
