# Troubleshooting

## Run is stuck in `QUEUED`

Runs stay queued when you have reached your plan's **concurrent run limit** (2 on Free, 25 on Pro). Wait for running jobs to finish, cancel stale runs, or upgrade. Queued runs expire after 1 hour and are marked `EXPIRED`.

## `QUOTA_EXCEEDED` error

Your workspace used all included runs for the month on the Free plan. Upgrade to Pro or wait for the next billing cycle. On Pro, check whether a spend cap paused new runs.

## `TIMED_OUT` status

The run exceeded the plan's maximum duration (5 min Free, 60 min Pro, 24 h Enterprise). Split long work into smaller jobs or use checkpoints.

## Deploy fails with `IMAGE_TOO_LARGE`

Docker images are limited to **10 GB** (compressed). Use multi-stage builds and slim base images.

## `ModuleNotFoundError` in Python jobs

Dependencies must be listed in `requirements.txt` next to the job file. Nimbus installs them at deploy time, not at run time. Redeploy after editing requirements.

## Environment variable is empty

Variables are scoped to a project. Check you set the variable in the same project as the job, and redeploy - running jobs do not pick up new variables until the next deploy.

## CLI says `token expired`

Run `nimbus login` again. CLI tokens expire after 30 days.

## Still stuck?

Check status.nimbus.example for incidents, then contact support (see *Support and SLA*).
