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
if [[ -n "$SCHEMA_PATH" ]]; then
  [[ "$SCHEMA_PATH" != /* && "$SCHEMA_PATH" != *..* ]] || exit 1
  mkdir -p "$(dirname "$SCHEMA_PATH")"
  cp "$root/schema/schema.yaml" "$SCHEMA_PATH"
fi
printf '%s\n' "$head" > .schema-sync
bash -c "$SETUP"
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
  git diff --stat
  printf '\n```\n'
} > "$body"
git config user.name 'github-actions[bot]'
git config user.email '41898282+github-actions[bot]@users.noreply.github.com'
git checkout -B "$branch"
git add .schema-sync
[[ -z "$SCHEMA_PATH" ]] || git add -- "$SCHEMA_PATH"
git commit -m "chore(schema-sync): sync schema.yaml to $head"
git push --force-with-lease origin "$branch"
pr=$(gh pr list --repo "$LIB_REPO" --head "$branch" --base "$base" --state open --json number --jq '.[0].number // empty')
if [[ -n "$pr" ]]; then
  gh pr edit "$pr" --repo "$LIB_REPO" --title "${prefix}chore(schema-sync): sync schema.yaml" --body-file "$body"
else
  gh pr create --repo "$LIB_REPO" --head "$branch" --base "$base" --draft --title "${prefix}chore(schema-sync): sync schema.yaml" --body-file "$body"
fi
