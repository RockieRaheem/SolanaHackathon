# Repository Working Rules

Before making any code, database, configuration, documentation, or interface change, read `docs/MVP_ROADMAP.md` in full.

Follow the roadmap in order. Work only on its first incomplete implementation slice unless the user explicitly changes the priority. Complete and verify the current slice against every listed completion gate, update its status and progress evidence, and commit the coherent change with a concise single-line commit message before starting another slice.

Do not mark a slice complete while required behaviour is missing, tests are failing, or verification has not been performed. Preserve unrelated user changes and never use sponsor or blockchain work to bypass the bursar completion gate.

Repository maintenance must remain truthful and reproducible. Do not rewrite commit dates or add meaningless file churn to manufacture recent activity. Record current verification evidence in the roadmap and README, regenerate generated files with their owning tool, and preserve the original dates of historical work.
