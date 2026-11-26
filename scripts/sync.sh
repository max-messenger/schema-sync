#!/usr/bin/env bash
set -euo pipefail
root="$PWD"
base="$BASE_BRANCH"
branch=sync/schema
prefix=''
if [[ "$MODE" == test ]]; then
  base=schema-sync-test
  branch=sync/schema-test
  prefix='[test] '
fi
[[ "$LIB_REPO" =~ ^[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+$ ]] || exit 1
phase='preparing checkout'
notify_failure() {
  local rc=$?
  trap - EXIT
  if (( rc != 0 )) && [[ "$phase" != publishing ]]; then
    echo "Sync failed during $phase (exit $rc)" >&2
    local pr log_url
    pr=$(gh pr list --repo "$LIB_REPO" --head "$branch" --base "$base" --state open --json number --jq '.[0].number // empty') || pr=''
    log_url="${GITHUB_SERVER_URL:-https://github.com}/${GITHUB_REPOSITORY:-max-messenger/schema-sync}/actions/runs/${GITHUB_RUN_ID:-unknown}"
    if [[ -n "$pr" ]]; then
      gh pr comment "$pr" --repo "$LIB_REPO" --body "Schema sync failed during $phase. [View workflow log]($log_url). The existing PR was not updated by this failed run." || echo 'Could not comment on existing PR' >&2
    fi
  fi
  exit "$rc"
}
trap notify_failure EXIT
gh auth setup-git
git clone --branch "$base" "https://github.com/$LIB_REPO.git" library
remote_ref=$(git -C library ls-remote --heads origin "refs/heads/$branch")
if [[ -n "$remote_ref" ]]; then
  git -C library fetch origin "+refs/heads/$branch:refs/remotes/origin/$branch"
fi
cd library
[[ -f .schema-sync ]] || { echo 'Missing .schema-sync cursor' >&2; exit 1; }
cursor=$(cat .schema-sync)
[[ "$cursor" =~ ^[0-9a-f]{40}$ ]] || { echo 'Invalid cursor' >&2; exit 1; }
head=$(git -C "$root/schema" rev-parse HEAD)
git -C "$root/schema" cat-file -e "$cursor^{commit}"
git -C "$root/schema" merge-base --is-ancestor "$cursor" "$head" || { echo 'Cursor is not an ancestor of schema HEAD' >&2; exit 1; }
if git -C "$root/schema" diff --quiet "$cursor" "$head" -- schema.yaml; then
  echo 'No schema delta'; exit 0
fi
phase='setup'
bash -c "$SETUP"
report=''
if [[ -n "${INSTRUCTIONS:-}" ]]; then
  [[ "$INSTRUCTIONS" =~ ^[a-zA-Z0-9_-]+$ ]] || { echo 'Invalid instruction name' >&2; exit 1; }
  instruction_dir="$root/engine/instructions"
  [[ -f "$instruction_dir/common.md" && -f "$instruction_dir/$INSTRUCTIONS.md" ]] || { echo 'Missing instruction' >&2; exit 1; }
  [[ ! -e CLAUDE.md ]] || { echo 'Existing CLAUDE.md would be overwritten' >&2; exit 1; }
  inputs=$(mktemp -d "$root/schema-sync-input.XXXXXX")
  git -C "$root/schema" diff "$cursor" "$head" -- schema.yaml > "$inputs/schema.diff"
  git -C "$root/schema" show "$head:schema.yaml" > "$inputs/schema.yaml"
  git -C "$root/schema" log --reverse --format='%H%n%aI%n%s%n' "$cursor..$head" > "$inputs/commits.txt"
  report="$inputs/report.md"
  status="$inputs/status"
  printf '/CLAUDE.md\n' >> .git/info/exclude
  cat > CLAUDE.md <<EOT
@$instruction_dir/common.md
@$instruction_dir/$INSTRUCTIONS.md

Входные файлы: дельта $inputs/schema.diff, эталон $inputs/schema.yaml, метаданные $inputs/commits.txt.
Отчёт: $report. Статус: $status.
EOT
  phase='AI agent'
  [[ -n "${ANTHROPIC_AUTH_TOKEN:-}" ]] || { echo 'Missing ANTHROPIC_AUTH_TOKEN' >&2; exit 1; }
  [[ "${AGENT_MAX_TURNS:-40}" =~ ^[1-9][0-9]*$ && "${AGENT_TIMEOUT_MINUTES:-30}" =~ ^[1-9][0-9]*$ ]] || exit 1
  timeout --signal=TERM --kill-after=30s "${AGENT_TIMEOUT_MINUTES:-30}m" claude -p --dangerously-skip-permissions --max-turns "${AGENT_MAX_TURNS:-40}" --output-format json 'Обработай дельту по инструкциям в CLAUDE.md. Запиши отчёт и статус.' > "$inputs/result.json"
  jq -e '.is_error == false' "$inputs/result.json" >/dev/null
  [[ -s "$report" && -f "$status" && $(cat "$status") == success ]] || { echo 'Agent did not report success' >&2; exit 1; }
fi
if [[ -n "$SCHEMA_PATH" ]]; then
  [[ "$SCHEMA_PATH" != /* && "$SCHEMA_PATH" != *..* ]] || exit 1
  mkdir -p "$(dirname "$SCHEMA_PATH")"
  git -C "$root/schema" show "$head:schema.yaml" > "$SCHEMA_PATH"
fi
printf '%s\n' "$head" > .schema-sync
phase='gates'
bash -c "$BUILD"
bash -c "$TEST"
bash -c "$LINT"
body=$(mktemp)
{
  if [[ -n "${DISPATCH_REF:-}" ]]; then
    printf '## Dispatch\n\n- Repository: %s\n- Ref: %s\n- Before: %s\n- After: %s\n\n' "${DISPATCH_REPO:-}" "$DISPATCH_REF" "${DISPATCH_BEFORE:-}" "${DISPATCH_AFTER:-}"
  fi
  echo '## Schema commits'
  git -C "$root/schema" log --reverse --format='- [%h](https://github.com/max-messenger/api-schema/commit/%H) %s' "$cursor..$head"
  printf '\n## Changed schema paths\n\n```\n'
  git -C "$root/schema" diff --name-only "$cursor" "$head" -- schema.yaml
  printf '\n```\n\n## Library changes\n\n```\n'
  git add -A
  git diff --cached --stat
  printf '\n```\n'
  if [[ -n "$report" ]]; then printf '\n## Agent report\n\n'; cat "$report"; fi
} > "$body"
phase='publishing'
git config user.name 'github-actions[bot]'
git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
git checkout -B "$branch"
git commit -m "chore(schema-sync): sync schema.yaml to $head"
git push --force-with-lease origin "$branch"
pr=$(gh pr list --repo "$LIB_REPO" --head "$branch" --base "$base" --state open --json number --jq '.[0].number // empty')
if [[ -n "$pr" ]]; then
  gh pr edit "$pr" --repo "$LIB_REPO" --title "${prefix}chore(schema-sync): sync schema.yaml" --body-file "$body"
else
  gh pr create --repo "$LIB_REPO" --head "$branch" --base "$base" --draft --title "${prefix}chore(schema-sync): sync schema.yaml" --body-file "$body"
fi
