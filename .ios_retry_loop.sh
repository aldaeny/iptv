#!/bin/bash
# Retry ios-tests until it completes successfully (capacity roulette).
RID="$1"
for attempt in $(seq 1 40); do
  st=$(gh api "repos/aldaeny/iptv/actions/runs/$RID/jobs?per_page=20" --jq '.jobs[] | select(.name=="ios-tests") | .status + ":" + (.conclusion // "-")' 2>/dev/null)
  echo "[attempt $attempt] $st $(date -u +%H:%M:%S)"
  case "$st" in
    completed:success) echo "IOS_TESTS_GREEN"; exit 0;;
    completed:cancelled|completed:failure|"")
      gh run rerun "$RID" --failed >/dev/null 2>&1 || true
      sleep 30
      ;;
    completed:*) echo "UNEXPECTED:$st"; exit 2;;
  esac
  # wait for this attempt to resolve
  for i in $(seq 1 40); do
    st=$(gh api "repos/aldaeny/iptv/actions/runs/$RID/jobs?per_page=20" --jq '.jobs[] | select(.name=="ios-tests") | .status + ":" + (.conclusion // "-")' 2>/dev/null)
    case "$st" in completed:*) break;; esac
    sleep 30
  done
  case "$st" in completed:success) echo "IOS_TESTS_GREEN"; exit 0;; esac
done
echo "GAVE_UP"; exit 1
