# schema-sync

Synchronizes `schema.yaml` from `max-messenger/api-schema` into client-library draft PRs. For Go, a headless Claude agent updates client code and writes a report before deterministic gates. Libraries without an instruction retain the schema-and-cursor-only behavior.

`libs.yaml` contains the repository, production base branch, optional vendored schema path, and explicit gate commands for each library. Change Go's `base_branch` to `v3` when that branch becomes the target. Production schema source is `main`. Test runs use `schema-sync-test` as the source and target base, and create draft PRs from `sync/schema-test`; production uses `sync/schema` and the configured base branch. Each target base must contain `.schema-sync` with an ancestor commit SHA from the corresponding schema branch.

Set `ANTHROPIC_AUTH_TOKEN` as an Actions secret for ai-proxy. `AGENT_MODELS` and `SUMMARY_MODELS` are ordered, comma-separated fallback lists; each has a total timeout in seconds. The agent gets the shared and per-library instructions; the separate summary sees only the old and new schema and their diff. The agent report is kept outside the checkout and appended to the PR. The pinned oasdiff version reports API compatibility risks; its coverage is limited and complex changes require review.

After a detected schema delta, an agent or gate failure preserves an existing PR and updates one failure comment. If no PR exists, it creates a draft PR containing only `.schema-sync-alert.md`; it does not move the cursor or publish partial code. A later successful run replaces that alert with the actual sync. The `schema-sync/completed` commit status is set to failure for alerts and success for completed runs. **Draft status and this status alone do not prevent merging**: branch protection must require `schema-sync/completed`, and its enforcement must be verified on each target branch. Go `v2` currently has no required status checks. Failures before delta detection, GitHub outages and token errors can prevent notification. Chat notifications are outside MVP.

To run the local tests, install `oasdiff` v1.11.7 and run `python3 -m unittest discover -s tests -v`.

Configure a classic PAT with `repo` scope as the `SCHEMA_SYNC_PAT` Actions secret. A `schema-changed` repository dispatch accepts `before_sha`, `after_sha`, `ref`, and `repo`; the source ref chooses the mode, while the delta is always calculated from the target base cursor. Manual dispatch selects a library and mode. Test branches and PRs are independent from production.

The job fails if the cursor is missing or not an ancestor of the schema HEAD, or if a gate fails. It exits without creating a PR when schema content has not changed. One concurrency group per library ensures newer runs cancel older ones. Never merge test PRs into production branches.
