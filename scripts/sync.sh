#!/usr/bin/env bash
set -euo pipefail
root="$PWD"
engine="$root/engine"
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
delta_ready=false
inputs=''
marker='<!-- schema-sync-failure -->'
run_url="${GITHUB_SERVER_URL:-https://github.com}/${GITHUB_REPOSITORY:-max-messenger/schema-sync}/actions/runs/${GITHUB_RUN_ID:-unknown}"

find_pr() {
  gh pr list --repo "$LIB_REPO" --head "$branch" --base "$base" --state open --json number --jq '.[0].number // empty'
}

set_sync_status() {
  local sha="$1" state="$2" description="$3"
  jq -n --arg state "$state" --arg target_url "$run_url" --arg description "$description" \
    '{state: $state, target_url: $target_url, description: $description, context: "schema-sync/completed"}' |
    gh api --method POST "repos/$LIB_REPO/statuses/$sha" --input - >/dev/null
}

failure_body() {
  printf '%s\n\n' "$marker"
  printf '## Синхронизация не выполнена\n\nБиблиотека: `%s`\n\n' "$LIB_REPO"
  printf 'Курсор: `%s` → целевая схема: `%s`\n\n' "$cursor" "$head"
  printf '[Изменения схемы](https://github.com/max-messenger/api-schema/compare/%s...%s) · [Запуск](%s)\n\n' "$cursor" "$head" "$run_url"
  printf 'Сбой на этапе: **%s**. Код не обновлён этим запуском; его гейты не пройдены.\n\n' "$phase"
  if [[ -s "$inputs/agent-error.log" ]]; then
    printf 'Причина сбоя агента:\n\n```\n'
    cat "$inputs/agent-error.log"
    printf '```\n\n'
  fi
  cat "$inputs/analysis.md"
}

update_comment() {
  local pr="$1" file="$2" comment_id payload
  comment_id=$(gh api --paginate "repos/$LIB_REPO/issues/$pr/comments" --jq ".[] | select(.body | contains(\"$marker\")) | .id" | head -n 1) || return 1
  payload=$(jq -n --rawfile body "$file" '{body: $body}') || return 1
  if [[ -n "$comment_id" ]]; then
    printf '%s' "$payload" | gh api --method PATCH "repos/$LIB_REPO/issues/comments/$comment_id" --input - >/dev/null
  else
    printf '%s' "$payload" | gh api --method POST "repos/$LIB_REPO/issues/$pr/comments" --input - >/dev/null
  fi
}

publish_failure() {
  local pr body alert
  body="$inputs/failure.md"
  failure_body > "$body" || return 1
  pr=$(find_pr) || { echo 'Could not find existing PR; notification not published' >&2; return 1; }
  if [[ -n "$pr" ]]; then
    update_comment "$pr" "$body" || return 1
    pr_head=$(gh pr view "$pr" --repo "$LIB_REPO" --json headRefOid --jq .headRefOid) || return 1
    set_sync_status "$pr_head" failure 'Schema sync failed; see PR comment' || echo 'Could not set failure status' >&2
    return
  fi
  # library is a disposable clone. Never publish partial agent changes.
  git reset --hard "origin/$base" >/dev/null || return 1
  git clean -fd >/dev/null || return 1
  alert=.schema-sync-alert.md
  [[ ! -e "$alert" ]] || { echo 'Alert file already exists in base branch' >&2; return 1; }
  cp "$body" "$alert" || return 1
  git checkout -B "$branch" >/dev/null || return 1
  git add -- "$alert" || return 1
  git -c user.name='github-actions[bot]' -c user.email='41898282+github-actions[bot]@users.noreply.github.com' commit -m 'chore(schema-sync): report failed schema sync' >/dev/null || return 1
  git push --force-with-lease origin "$branch" || return 1
  gh pr create --repo "$LIB_REPO" --head "$branch" --base "$base" --draft --title "${prefix}[требуется вмешательство] schema-sync" --body-file "$body" >/dev/null || return 1
  set_sync_status "$(git rev-parse HEAD)" failure 'Schema sync failed; code not updated' || echo 'Could not set failure status' >&2
}

on_exit() {
  local rc=$?
  trap - EXIT
  if (( rc != 0 )); then
    echo "Sync failed during $phase (exit $rc)" >&2
    if [[ "$delta_ready" == true && "$phase" != publishing ]]; then
      publish_failure || echo 'Failed to publish schema change notification' >&2
    fi
  fi
  exit "$rc"
}
trap on_exit EXIT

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
inputs=$(mktemp -d "$root/schema-sync-input.XXXXXX")
printf '## Совместимость контракта API\n\nПроверка совместимости не выполнена.\n' > "$inputs/analysis.md"
delta_ready=true
phase='preparing schema analysis'
git -C "$root/schema" diff "$cursor" "$head" -- schema.yaml > "$inputs/schema.diff"
git -C "$root/schema" show "$cursor:schema.yaml" > "$inputs/old.yaml"
git -C "$root/schema" show "$head:schema.yaml" > "$inputs/schema.yaml"
git -C "$root/schema" log --reverse --format='%H%n%aI%n%s%n' "$cursor..$head" > "$inputs/commits.txt"
if python3 "$engine/scripts/schema-analysis.py" "$inputs/old.yaml" "$inputs/schema.yaml" > "$inputs/analysis.tmp"; then
  mv "$inputs/analysis.tmp" "$inputs/analysis.md"
fi
printf 'Сводку получить не удалось.\n' > "$inputs/summary.md"
if ! python3 "$engine/scripts/model-run.py" summary "$inputs"; then
  echo 'Schema summary unavailable' >&2
fi
phase='setup'
bash -c "$SETUP"
report=''
if [[ -n "${INSTRUCTIONS:-}" ]]; then
  [[ "$INSTRUCTIONS" =~ ^[a-zA-Z0-9_-]+$ ]] || { echo 'Invalid instruction name' >&2; exit 1; }
  instruction_dir="$engine/instructions"
  [[ -f "$instruction_dir/common.md" && -f "$instruction_dir/$INSTRUCTIONS.md" ]] || { echo 'Missing instruction' >&2; exit 1; }
  [[ ! -e CLAUDE.md ]] || { echo 'Existing CLAUDE.md would be overwritten' >&2; exit 1; }
  report="$inputs/report.md"
  printf '/CLAUDE.md\n' >> .git/info/exclude
  cat > CLAUDE.md <<EOT
@$instruction_dir/common.md
@$instruction_dir/$INSTRUCTIONS.md

Входные файлы: дельта $inputs/schema.diff, эталон $inputs/schema.yaml, метаданные $inputs/commits.txt.
Отчёт: $report. Статус: $inputs/status.
EOT
  phase='AI agent'
  if ! python3 "$engine/scripts/model-run.py" agent "$inputs" 2> "$inputs/agent-error.log"; then
    cat "$inputs/agent-error.log" >&2
    exit 1
  fi
fi
if [[ -n "$SCHEMA_PATH" ]]; then
  [[ "$SCHEMA_PATH" != /* && "$SCHEMA_PATH" != *..* ]] || exit 1
  mkdir -p "$(dirname "$SCHEMA_PATH")"
  cp "$inputs/schema.yaml" "$SCHEMA_PATH"
fi
printf '%s\n' "$head" > .schema-sync
phase='gates'
bash -c "$BUILD"
bash -c "$TEST"
bash -c "$LINT"
body="$inputs/pr.md"
{
  if [[ -n "${DISPATCH_REF:-}" ]]; then
    printf '## Dispatch\n\n- Repository: %s\n- Ref: %s\n- Before: %s\n- After: %s\n\n' "${DISPATCH_REPO:-}" "$DISPATCH_REF" "${DISPATCH_BEFORE:-}" "${DISPATCH_AFTER:-}"
  fi
  printf '## Сводка изменений контракта\n\n'
  cat "$inputs/summary.md"
  printf '\n'
  cat "$inputs/analysis.md"
  printf '\n\n## Schema commits\n\n'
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
pr=$(find_pr)
if [[ -n "$pr" ]]; then
  gh pr edit "$pr" --repo "$LIB_REPO" --title "${prefix}chore(schema-sync): sync schema.yaml" --body-file "$body"
  printf '%s\n\nСинхронизация восстановлена. Актуальные изменения и результаты проверок — в PR.\n' "$marker" > "$inputs/recovered.md"
  # Only update an existing failure comment; do not add one on a normal run.
  comment_id=$(gh api --paginate "repos/$LIB_REPO/issues/$pr/comments" --jq ".[] | select(.body | contains(\"$marker\")) | .id" | head -n 1)
  if [[ -n "$comment_id" ]]; then update_comment "$pr" "$inputs/recovered.md"; fi
else
  gh pr create --repo "$LIB_REPO" --head "$branch" --base "$base" --draft --title "${prefix}chore(schema-sync): sync schema.yaml" --body-file "$body"
fi
set_sync_status "$(git rev-parse HEAD)" success 'Schema sync and gates completed'
