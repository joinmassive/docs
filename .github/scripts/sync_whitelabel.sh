#!/usr/bin/env bash
# Commits the upstream whitelabel changes made since the last synced commit on top of the current branch.
# The upstream generator overwrites its output folders, so it runs for both upstream commits and git merges the difference.
# That keeps our own edits to the generated pages.
# Prints "status=unchanged", "status=synced" or "status=conflict".
set -euo pipefail

UPSTREAM="${UPSTREAM:-https://github.com/agentfirstdev/whitelabel.git}"
SHA_FILE=.github/whitelabel-synced-sha

work=$(mktemp -d)
trap 'git worktree remove --force "$work/docs" 2>/dev/null || true; rm -rf "$work"' EXIT

git clone --quiet "$UPSTREAM" "$work/upstream"
old=$(cat "$SHA_FILE")
new=$(git -C "$work/upstream" rev-parse HEAD)

if [ "$old" = "$new" ]; then
  echo "status=unchanged"
  exit 0
fi

git worktree add --quiet --detach "$work/docs" HEAD
# The generator writes into the git repository that contains its parent folder.
mv "$work/upstream" "$work/docs/.whitelabel-tmp"

# render <upstream commit> <parent commit>: prints a commit holding the generated pages.
render() {
  # Command substitution does not inherit errexit.
  set -e
  cd "$work/docs"
  git -C .whitelabel-tmp checkout --quiet "$1"
  node .whitelabel-tmp/scripts/whitelabel.js \
    --path 'web-render' \
    --company 'Massive' \
    --email 'support@joinmassive.com' \
    --endpoint 'render.joinmassive.com' \
    --dashboard 'https://dashboard.joinmassive.com' \
    --checkout 'https://dashboard.joinmassive.com/plans' >&2
  git add --all web-render snippets/whitelabel
  git commit-tree "$(git write-tree)" -p "$2" -m "chore(web-render): sync from agentfirstdev/whitelabel@${1:0:7}"
}

base=$(render "$old" HEAD)
target=$(render "$new" "$base")

status=synced
if ! git cherry-pick --no-commit "$target" >&2; then
  # A failure without unmerged files is a real error, not a conflict to resolve.
  [ -n "$(git ls-files --unmerged)" ] || exit 1
  status=conflict
fi
echo "$new" > "$SHA_FILE"
git add --all web-render snippets/whitelabel "$SHA_FILE"
git commit --quiet --no-verify -m "chore(web-render): sync from agentfirstdev/whitelabel@${new:0:7}"

echo "status=$status"
echo "upstream_sha=${new:0:7}"
