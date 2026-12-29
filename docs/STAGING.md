# Staging

Staging is a preview deployment of the `staging` branch, with its own data.
Nothing in it is shared with production: not the URL, not the tables.

- **URL**: https://mizan-recon-git-staging-moamen2006computer-4194.vercel.app
  (the branch alias Vercel gives the `staging` branch, so it moves with the branch
  instead of changing with every commit)
- **Data**: the `staging` schema in the same Neon cluster. `RECON_SCHEMA=staging` is set
  on the preview environment only; every connection sets `search_path` to that schema
  and creates it if it is missing, so staging has its own `runs`, `invoices`,
  `payments`, `bank_txns`, `matches` and `discrepancies` tables. A run created in
  staging cannot appear in production.
- **Environment**: preview scope carries `RECON_SCHEMA`, its own `RECON_WRITE_KEY`
  (a different value from production's), and inherits `DATABASE_URL`. Production values
  are untouched, and `RECON_SCHEMA` is unset there, so production keeps the default
  schema.
- **Access**: deployment protection is off for this project, so the staging URL answers
  without a Vercel login. It is a demo environment on invented data; there is nothing
  private behind it.

## Why not a second Vercel project

A second project would work, but every deploy to it counts against the same free-tier
daily deploy budget as production, and the account has hit that limit. A preview
deployment from a branch gives the same thing without a second project.

## How to check it is really separate

```bash
# each environment has its own run list
curl -s https://mizan-recon.vercel.app/api/runs | jq '.count'
curl -s https://mizan-recon-git-staging-moamen2006computer-4194.vercel.app/api/runs | jq '.count'

# a preview run in staging leaves production's list alone
curl -s -X POST https://mizan-recon-git-staging-moamen2006computer-4194.vercel.app/api/runs/preview >/dev/null
curl -s https://mizan-recon.vercel.app/api/runs | jq '.count'
```

## Deploying to staging

Push to the `staging` branch; Vercel builds a preview deployment and moves the branch
alias to it. CI runs the suite on that branch too, with metrics publishing still
limited to main.
