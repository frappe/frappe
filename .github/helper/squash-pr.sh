#!/bin/bash
set -euo pipefail

work=$(mktemp -d)
cd "$work"
git init -q --bare
git remote add base "https://github.com/$REPO.git"
git remote add head "https://github.com/$HEAD_REPO.git"
for remote in base head; do
	git config "remote.$remote.promisor" true
	git config "remote.$remote.partialclonefilter" blob:none
done
git fetch -q --filter=blob:none base "+refs/heads/$BASE:refs/remotes/base/$BASE"
git fetch -q --filter=blob:none head "$HEAD_SHA"

parent=$(git merge-base "$HEAD_SHA" "base/$BASE")
people=()
while IFS= read -r person; do
	people+=("$person")
done < <(git log --reverse --no-merges --format='%an <%ae>' "$parent..$HEAD_SHA" | awk '!seen[$0]++')
if [ "${#people[@]}" -eq 0 ]; then
	echo "nothing to squash"
	exit 0
fi

message="$TITLE (#$PR)"
if [ "${#people[@]}" -gt 1 ]; then
	message+=$'\n'
	for person in "${people[@]:1}"; do
		message+=$'\n'"Co-authored-by: $person"
	done
fi

export GIT_AUTHOR_NAME="${people[0]% <*}"
GIT_AUTHOR_EMAIL="${people[0]##*<}"
export GIT_AUTHOR_EMAIL="${GIT_AUTHOR_EMAIL%>}"
export GIT_COMMITTER_NAME="$BOT_NAME" GIT_COMMITTER_EMAIL="$BOT_EMAIL"
commit=$(git commit-tree "$HEAD_SHA^{tree}" -p "$parent" -m "$message")

auth=$(printf 'x-access-token:%s' "$GH_TOKEN" | base64 | tr -d '\n')
git -c "http.extraheader=AUTHORIZATION: basic $auth" push -q \
	"--force-with-lease=refs/heads/$HEAD_REF:$HEAD_SHA" head "$commit:refs/heads/$HEAD_REF"
echo "commit=$commit" >> "${GITHUB_OUTPUT:-/dev/null}"
echo "squashed $HEAD_SHA into $commit on $parent"
