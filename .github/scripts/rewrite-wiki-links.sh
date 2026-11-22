#!/usr/bin/env bash
# Rewrite the Markdown links of one page in docs/install/ for the GitHub wiki.
#
# Reads the page on stdin and writes it to stdout. The one argument is the repository's
# blob URL on main, such as https://github.com/OWNER/REPO/blob/main.
#
#   [x](runner.md#enroll)       ->  [x](runner#enroll)          another install page
#   [x](README.md)              ->  [x](Home)                   the index is the wiki's Home
#   [x](../adr/0004-a.md)       ->  [x](BLOB/docs/adr/0004-a.md)  a file elsewhere in docs/
#   [x](../../deploy/core/)     ->  [x](BLOB/deploy/core/)        a file elsewhere in the repo
#
# Absolute URLs and same-page anchors (#section) pass through unchanged.
set -euo pipefail

if [[ $# -ne 1 ]]; then
  echo "usage: $0 REPOSITORY_BLOB_URL < page.md > wiki-page.md" >&2
  exit 2
fi
blob_url="$1"

# `../../` must be rewritten before `../`, or it would gain an extra `docs/`.
sed -E \
  -e 's|\]\(\./|](|g' \
  -e 's|\]\(README\.md(#[^)]*)?\)|](Home\1)|g' \
  -e 's|\]\(([A-Za-z0-9_-]+)\.md(#[^)]*)?\)|](\1\2)|g' \
  -e 's|\]\(\.\./\.\./([^)]*)\)|]('"${blob_url}"'/\1)|g' \
  -e 's|\]\(\.\./([^)]*)\)|]('"${blob_url}"'/docs/\1)|g'
