#!/usr/bin/env bash
# Sets the output "tested" to true if a run that recorded $ARTIFACT passed.
# Any doubt or error leaves it false, and the tests run.
set -u

tested=false
# Runs of forks are ignored, since a fork can change what its workflows do
runs=$(gh api "repos/$GITHUB_REPOSITORY/actions/artifacts?name=$ARTIFACT&per_page=100" --jq '
  .artifacts[] | select(.expired | not) | .workflow_run
  | select(.repository_id == .head_repository_id) | .id') || runs=""

for run in $runs; do
  jobs=$(gh api --paginate "repos/$GITHUB_REPOSITORY/actions/runs/$run/jobs?per_page=100" \
    --jq '.jobs[] | "\(.conclusion) \(.name)"') || continue
  # macOS is optional: GitHub often has no free machine for it
  failed=$(grep -vE '^(success|skipped) |macos' <<< "$jobs")
  if [[ -z "$failed" ]] && grep -qxF "success $LAST_JOB" <<< "$jobs"; then
    tested=true
    echo "The same code passed in https://github.com/$GITHUB_REPOSITORY/actions/runs/$run"
    break
  fi
done

[[ "$tested" == true ]] || echo "This code has not been tested yet"
echo "tested=$tested" >> "$GITHUB_OUTPUT"
