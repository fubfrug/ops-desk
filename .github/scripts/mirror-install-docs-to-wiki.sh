#!/usr/bin/env bash
# Mirror docs/install/ to the repository's GitHub wiki. The wiki becomes a generated copy:
# every page in it is replaced, so edit the guides in docs/install/, never in the wiki.
#
# Run from the repository root in GitHub Actions. Needs GITHUB_TOKEN (contents: write),
# GITHUB_REPOSITORY, and GITHUB_SERVER_URL.
set -euo pipefail

SOURCE_DIR="docs/install"
SCRIPTS_DIR="$(dirname "$0")"
WIKI_DIR="$(mktemp -d)"
BLOB_URL="${GITHUB_SERVER_URL}/${GITHUB_REPOSITORY}/blob/main"
WIKI_URL="${GITHUB_SERVER_URL}/${GITHUB_REPOSITORY}.wiki.git"

# Hand git the token through its environment, so it is never on a command line or in a URL.
use_token_for_git() {
  local basic_auth
  basic_auth="$(printf 'x-access-token:%s' "$GITHUB_TOKEN" | base64 | tr -d '\n')"
  export GIT_CONFIG_COUNT=1
  export GIT_CONFIG_KEY_0="http.${GITHUB_SERVER_URL}/.extraheader"
  export GIT_CONFIG_VALUE_0="AUTHORIZATION: basic ${basic_auth}"
}

# Only the latest wiki commit is needed: every page is replaced, and the push adds one commit.
clone_wiki() {
  if git clone --quiet --depth 1 "$WIKI_URL" "$WIKI_DIR"; then
    return
  fi
  cat >&2 <<EOF
error: cannot clone the wiki repository ${WIKI_URL}.
If git said the repository was not found, the wiki does not exist yet.
GitHub creates it only when the wiki has its first page. To create it:
  1. Open ${GITHUB_SERVER_URL}/${GITHUB_REPOSITORY}/settings and turn on Wikis under Features.
  2. Open ${GITHUB_SERVER_URL}/${GITHUB_REPOSITORY}/wiki and click "Create the first page".
  3. Save the page with any text. This workflow replaces it.
  4. Run this workflow again.
EOF
  exit 1
}

# The wiki page name of a guide: the index is Home, every other page keeps its file name.
page_name() {
  local file_name
  file_name="$(basename "$1" .md)"
  if [[ "$file_name" == "README" ]]; then
    echo "Home"
  else
    echo "$file_name"
  fi
}

write_pages() {
  local source_file wiki_file
  for source_file in "$SOURCE_DIR"/*.md; do
    wiki_file="$WIKI_DIR/$(page_name "$source_file").md"
    "$SCRIPTS_DIR/rewrite-wiki-links.sh" "$BLOB_URL" < "$source_file" > "$wiki_file"
  done
}

# The sidebar lists the pages in the order the index links them, with each page's title.
write_sidebar() {
  local linked_file title
  {
    echo "- [Home](Home)"
    grep --only-matching --extended-regexp '\]\([A-Za-z0-9_-]+\.md' "$SOURCE_DIR/README.md" \
      | sed -E 's/^\]\(//' | awk '!seen[$0]++' \
      | while read -r linked_file; do
          title="$(head -n 1 "$SOURCE_DIR/$linked_file" | sed -E 's/^# //')"
          echo "- [${title}]($(page_name "$linked_file"))"
        done
  } > "$WIKI_DIR/_Sidebar.md"
}

write_footer() {
  cat > "$WIKI_DIR/_Footer.md" <<EOF
This wiki is generated from [\`${SOURCE_DIR}/\`](${BLOB_URL}/${SOURCE_DIR}) on \`main\`. Edit the guides there, not here.
EOF
}

publish() {
  local source_commit
  source_commit="$(git rev-parse --short HEAD)"
  cd "$WIKI_DIR"
  git add --all
  if git diff --cached --quiet; then
    echo "The wiki already matches ${SOURCE_DIR}/."
    return
  fi
  git -c user.name="github-actions[bot]" \
    -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
    commit --quiet --message "Mirror ${SOURCE_DIR}/ from ${source_commit}"
  git push --quiet origin HEAD
  echo "Published ${SOURCE_DIR}/ from ${source_commit} to the wiki."
}

use_token_for_git
clone_wiki
# Replace every page, so a guide removed from docs/install/ leaves the wiki too.
find "$WIKI_DIR" -mindepth 1 -maxdepth 1 -name '*.md' -delete
write_pages
write_sidebar
write_footer
publish
