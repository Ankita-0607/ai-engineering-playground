# Getting Started with Nimbus Cloud

Nimbus Cloud is a managed platform for running background jobs, scheduled tasks, and event-driven workflows. You define a **Job** in code, deploy it, and Nimbus runs it on demand, on a schedule, or in response to a webhook.

## Core concepts

- **Workspace**: the top-level container for your projects, members, and billing. Every account starts with one workspace.
- **Project**: a group of related jobs that share environment variables and secrets. A workspace can hold up to 50 projects.
- **Job**: a unit of code (Python 3.11+, Node.js 20+, or a Docker image) that Nimbus executes.
- **Run**: a single execution of a job. Each run has a unique run ID that starts with `run_`.
- **Trigger**: what starts a run - a manual call, a cron schedule, or an incoming webhook.

## Quickstart

1. Install the CLI: `pip install nimbus-cli` (or `npm install -g @nimbus/cli`).
2. Log in: `nimbus login`. This opens a browser and stores a token in `~/.nimbus/credentials`.
3. Create a project: `nimbus projects create my-first-project`.
4. Deploy a job: `nimbus deploy jobs/hello.py --project my-first-project`.
5. Run it: `nimbus run hello`. Logs stream to your terminal.

## Regions

Nimbus runs in three regions: `us-east` (default), `eu-west`, and `ap-south`. The region is chosen when a project is created and **cannot be changed later**. To move a project to another region, export its jobs and redeploy them into a new project.

## Next steps

- Read *Plans and Limits* to understand run quotas.
- Read *API Authentication* to call Nimbus from your own services.
