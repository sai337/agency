#!/usr/bin/env sh
# Fails if the repo contains private-data patterns. Extra terms can be kept
# outside the repo in $HOME/.agency-denylist (one regex per line).
set -eu
cd "$(dirname "$0")/.."
status=0
# AWS account IDs (12 digits standing alone), internal-looking hosts, private keys
if git grep -nIE '(^|[^0-9])[0-9]{12}([^0-9]|$)|\.internal\b|\.corp\b|BEGIN (RSA|EC|OPENSSH) PRIVATE KEY' -- . ':!scripts/check_private.sh'; then status=1; fi
if [ -f "$HOME/.agency-denylist" ]; then
  if git grep -nIiE -f "$HOME/.agency-denylist" -- . ':!scripts/check_private.sh'; then status=1; fi
fi
if git log --format='%B' | grep -qiE 'co-authored-by|claude\.ai/code'; then echo "co-author or session line in git log"; status=1; fi
[ "$status" -eq 0 ] && echo "check_private: clean"
exit "$status"
