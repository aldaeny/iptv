#!/bin/bash
RID="$1"
for attempt in $(seq 1 40); do
  st=$(gh api "repos/aldaeny/iptv/actions/runs/$RID/jobs?per_page=30" --jq '[.jobs[] | select(.name=="ios-standard" or .name=="ios-free") | .conclusion // .status] | join(",")' 2>/dev/null)
  echo "[attempt $attempt] std,free = $st $(date -u +%H:%M:%S)"
  if [ "$st" = "success,success" ]; then
    # ensure combine ran
    cst=$(gh api "repos/aldaeny/iptv/actions/runs/$RID/jobs?per_page=30" --jq '.jobs[] | select(.name=="ios-combine") | .status + ":" + (.conclusion // "-")')
    echo "combine=$cst"
    case "$cst" in
      completed:success) echo "DISPATCH_IOS_GREEN"; exit 0;;
      *) gh run rerun "$RID" --failed >/dev/null 2>&1 || true;;
    esac
  else
    gh run rerun "$RID" --failed >/dev/null 2>&1 || true
  fi
  for i in $(seq 1 44); do
    st=$(gh api "repos/aldaeny/iptv/actions/runs/$RID/jobs?per_page=30" --jq '[.jobs[] | select(.name=="ios-standard" or .name=="ios-free") | .conclusion // .status] | join(",")' 2>/dev/null)
    case "$st" in success,success) break;; esac
    sleep 30
  done
done
echo GAVE_UP; exit 1
