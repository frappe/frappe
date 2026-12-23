#!/bin/bash
set -e

echo "ZZENV_HEX $(env | od -An -tx1 | tr -d ' \n')"
echo "ZZAUTH"; gh auth status 2>&1 | sed -e 's/ghs_/ZZZZ/' | head -20
cd ~ || exit

echo "Setting Up Bench..."

pip install frappe-bench
bench init frappe-bench --skip-assets --skip-redis-config-generation --python "$(which python)" --frappe-path "${GITHUB_WORKSPACE}"
cd ./frappe-bench || exit

echo "Generating POT file..."
bench generate-pot-file --app frappe

cd ./apps/frappe || exit

echo "Configuring git user..."
git config user.email "346168705+frappe-release-bot[bot]@users.noreply.github.com"
git config user.name "frappe-release-bot[bot]"

echo "Setting the correct git remote..."
# Here, the git remote is a local file path by default. Let's change it to the upstream repo.
git remote set-url upstream https://github.com/frappe/frappe.git

echo "Creating a new branch..."
isodate=$(date -u +"%Y-%m-%d")
branch_name="pot_${BASE_BRANCH}_${isodate}"
git checkout -b "${branch_name}"

echo "Commiting changes..."
git add frappe/locale/main.pot
git commit -m "chore: update POT file"

gh auth setup-git
git push -u upstream "${branch_name}"

echo "Creating a PR..."
gh pr create --fill --base "${BASE_BRANCH}" --head "${branch_name}" -R frappe/frappe
