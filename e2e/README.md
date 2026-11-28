# Browser verification

The Playwright suite uses the normal Supabase sign-in flow; it has no authentication bypass.

- `pnpm test:e2e` runs public route and security smoke tests.
- `pnpm test:e2e:auth` verifies the owner, bursar, cashier, and auditor read-only boundaries.
- `pnpm test:e2e:mutating` runs financial mutations only after `scripts/verify-e2e-env.mjs` confirms an exact school UUID, an `E2E-` school-name prefix, dedicated credentials, and `E2E_ALLOW_MUTATIONS=true`.
- `pnpm test:e2e:list` validates discovery without changing data.

Copy the E2E variables from `.env.example` into the local uncommitted `.env`. Never target shared pilot or production data. Failure traces, screenshots, and video are written to ignored Playwright artifact directories.
