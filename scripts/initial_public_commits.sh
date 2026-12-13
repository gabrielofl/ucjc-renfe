#!/bin/sh
set -eu

cd "$(dirname "$0")/.."

if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "Run this script inside the initialized project repository." >&2
  exit 1
fi
if git rev-parse --verify HEAD >/dev/null 2>&1; then
  echo "This script is for a repository with no commits. It will not rewrite or extend existing history." >&2
  exit 1
fi
if ! git diff --cached --quiet; then
  echo "The index already has staged changes. Unstage or commit them before running this script." >&2
  exit 1
fi
if ! git var GIT_AUTHOR_IDENT >/dev/null 2>&1; then
  echo "Configure your Git author name and email before running this script." >&2
  exit 1
fi

commit_group() {
  message=$1
  shift
  git add -A -- "$@"
  if git diff --cached --quiet; then
    echo "No files staged for: $message" >&2
    exit 1
  fi
  git commit -m "$message"
}

# 1/5: project overview, local setup, and repository hygiene.
commit_group "chore: add project overview and local setup" \
  .gitignore .dockerignore .editorconfig .env.example .prettierrc.json \
  Makefile README.md dev.py docker-compose.yml pyproject.toml requirements.txt

# 2/5: browser app, map assets, and locally served libraries.
commit_group "feat: add the railway control frontend" frontend

# 3/5: backend, its shared support code, schema, and assistant implementation.
commit_group "feat: add backend and assistant services" \
  backend services/common services/db \
  services/ai/analysis.py services/ai/ave_analysis.py \
  services/ai/endpoints.py services/ai/scenarios.py services/ai/server.py

# 4/5: feed collection, notebooks, and fixtures/tests.
commit_group "feat: add data pipeline and analysis" \
  services/requirements.txt \
  services/collector/build_route_data.py services/collector/main.py \
  services/collector/multi_source_etl.py services/collector/pipeline.py \
  services/collector/schedule.py \
  notebooks tests

# 5/5: container and Kubernetes deployment files; the RunPod experiment is excluded.
commit_group "build: add container and Kubernetes deployment" \
  k8s services/web \
  services/ai/Dockerfile services/collector/Dockerfile

echo "Created five commits. Review with: git log --oneline --decorate -5"
echo "The helper script, docs/, runpod/, coursework document, and local generated data were left out."
