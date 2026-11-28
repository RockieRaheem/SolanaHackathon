# Repository verification helpers

Root scripts protect browser verification from unsafe targets. `verify-e2e-env.mjs` validates required credentials and, for mutating journeys, refuses to continue without the explicit mutation switch and dedicated `E2E-` school identity.

Database-specific verification lives under `apps/backend/scripts`; those checks validate PostgreSQL RLS, grants, constraints, indexes, triggers, and immutable evidence against the configured Supabase database. Read each script before running it against a shared environment.
