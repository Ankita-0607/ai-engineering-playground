# Plans and Limits

Nimbus Cloud offers three plans. All prices are per workspace per month.

| Plan | Price | Included runs / month | Max run duration | Concurrent runs | Log retention |
|---|---|---|---|---|---|
| Free | $0 | 1,000 | 5 minutes | 2 | 3 days |
| Pro | $49 | 100,000 | 60 minutes | 25 | 30 days |
| Enterprise | Custom (from $1,500) | Custom | 24 hours | 500+ | 1 year |

## Overages

- **Free** plan: when you reach 1,000 runs, new runs are rejected with error `QUOTA_EXCEEDED` until the next billing cycle. There are no overage charges on Free.
- **Pro** plan: runs beyond 100,000 are billed at **$0.40 per 1,000 runs**. You can set a spending cap in *Settings → Billing → Spend cap*; when the cap is hit, new runs are paused rather than rejected.
- **Enterprise**: overage terms are defined in your contract.

## Run duration

A run that exceeds its plan's maximum duration is stopped and marked `TIMED_OUT`. Timed-out runs still count toward your monthly run quota.

## Team members

- Free: up to 3 members.
- Pro: up to 20 members. Additional seats cost $10 per member per month.
- Enterprise: unlimited members, with SSO (SAML/OIDC) and SCIM provisioning.

## Changing plans

Upgrades take effect immediately and are prorated. Downgrades take effect at the end of the current billing cycle. If you downgrade from Pro to Free while using more than 3 members, the extra members lose access at the end of the cycle.
