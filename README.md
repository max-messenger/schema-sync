# schema-sync

Synchronizes `schema.yaml` from `max-messenger/api-schema` into client-library draft PRs. The current implementation updates the vendored schema and cursor; it does not generate client code.

`libs.yaml` contains the repository, production base branch, optional vendored schema path, and explicit gate commands for each library. Change Go's `base_branch` to `v3` when that branch becomes the target. Production schema source is `main`. Test runs use `schema-sync-test` as the source and target base, and create draft PRs from `sync/schema-test`; production uses `sync/schema` and the configured base branch. Each target base must contain `.schema-sync` with an ancestor commit SHA from the corresponding schema branch.

Configure a classic PAT with `repo` scope as the `SCHEMA_SYNC_PAT` Actions secret. A `schema-changed` repository dispatch accepts `before_sha`, `after_sha`, `ref`, and `repo`; the source ref chooses the mode, while the delta is always calculated from the target base cursor. Manual dispatch selects a library and mode. Test branches and PRs are independent from production.

The job fails if the cursor is missing or not an ancestor of the schema HEAD, or if a gate fails. It exits without creating a PR when schema content has not changed. One concurrency group per library ensures newer runs cancel older ones. Never merge test PRs into production branches.
