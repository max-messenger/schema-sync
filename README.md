# schema-sync

Synchronizes `schema.yaml` from `max-messenger/api-schema` into client-library draft PRs. For Go, a headless Claude agent updates client code and writes a report before deterministic gates. Libraries without an instruction retain the schema-and-cursor-only behavior.

`libs.yaml` contains the repository, production base branch, optional vendored schema path, and explicit gate commands for each library. Change Go's `base_branch` to `v3` when that branch becomes the target. Production schema source is `main`. Test runs use `schema-sync-test` as the source and target base, and create draft PRs from `sync/schema-test`; production uses `sync/schema` and the configured base branch. Each target base must contain `.schema-sync` with an ancestor commit SHA from the corresponding schema branch.

Set `ANTHROPIC_AUTH_TOKEN` as an Actions secret for ai-proxy. The workflow sets the proxy URL, model, maximum turns and timeout; Go instructions live in `instructions/`. The agent report is appended to the PR body and is kept outside the library checkout. An agent or gate failure leaves an existing PR unchanged and comments with a link to the run.

Configure a classic PAT with `repo` scope as the `SCHEMA_SYNC_PAT` Actions secret. A `schema-changed` repository dispatch accepts `before_sha`, `after_sha`, `ref`, and `repo`; the source ref chooses the mode, while the delta is always calculated from the target base cursor. Manual dispatch selects a library and mode. Test branches and PRs are independent from production.

The job fails if the cursor is missing or not an ancestor of the schema HEAD, or if a gate fails. It exits without creating a PR when schema content has not changed. One concurrency group per library ensures newer runs cancel older ones. Never merge test PRs into production branches.
