PYTHON ?= python3

.PHONY: preview preview-stop k8s-manifests

# Local UI review: PostgreSQL runs in Docker Compose; app processes use .venv when present.
preview:
	$(PYTHON) dev.py

# Stop only the local database container started for preview; keeps its data volume.
preview-stop:
	docker compose stop postgres

# Render the Kubernetes config map plus the manifests in k8s/base.yaml.
k8s-manifests:
	$(PYTHON) k8s/render.py
