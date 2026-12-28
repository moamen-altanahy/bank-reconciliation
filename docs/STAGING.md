# Staging

Staging is a preview deployment of the `staging` branch, with its own database.
Nothing in it is shared with production: not the URL, not the data.

## What it is

- **URL**: the branch alias Vercel gives the `staging` branch,
  `https://mizan-recon-git-staging-<team>.vercel.app`. It moves with the branch and
  stays stable, unlike a per-commit preview URL.
- **Data**: its own database, `mizan_staging`, created in the same Neon project as
  production. Same engine, separate tables: a run created in staging never appears in
  production, and the sample run is seeded independently in each.
- **Environment**: the preview scope of the Vercel project carries `DATABASE_URL` for
  `mizan_staging` and the same `RECON_WRITE_KEY`. Production values are untouched.

## Why not a second Vercel project

A second project would work, but every deploy to it counts against the same free-tier
daily deploy budget as production. A preview deployment from a branch does not add a
project and gives the same thing: a separate URL, a separate environment, separate
data.

## How to check it is really separate

```bash
# the two URLs answer with their own run lists
curl -s https://mizan-recon.vercel.app/api/runs | jq '.count, .runs[0].id'
curl -s https://mizan-recon-git-staging-<team>.vercel.app/api/runs | jq '.count, .runs[0].id'

# a preview run in staging does not appear in production
curl -s -X POST https://mizan-recon-git-staging-<team>.vercel.app/api/runs/preview >/dev/null
curl -s https://mizan-recon.vercel.app/api/runs | jq '.count'
```

## Deploying to staging

Push to the `staging` branch. Vercel builds a preview deployment for it and moves the
branch alias to that build.
