# Local builds, disposable recovery tests and explicit GHCR publication.
PYTHON ?= python3
PLATFORM ?=
.PHONY: help matrix check pre-push build publish
help:
	@echo "check / pre-push / matrix / build-mariadb-<major> / test-mariadb-<major> / publish-mariadb-<major> / publish"
matrix:
	@$(PYTHON) tools/images.py matrix
check:
	@$(PYTHON) tools/check.py
pre-push:
	@$(PYTHON) tools/pre_push.py
	@$(MAKE) check
	@DB_ENV_FILE=.env.example docker compose --env-file .env.example -f docker-compose.local.yml config --quiet
build: build-mariadb-10 build-mariadb-11 build-mariadb-12
publish:
	$(PYTHON) tools/images.py publish
build-mariadb-%:
	$(PYTHON) tools/images.py build --major $*
test-mariadb-interop-%:
	$(PYTHON) tools/interop.py --major $*
test-mariadb-%:
	$(PYTHON) tools/integration.py --major $*
scan-mariadb-%:
	$(PYTHON) tools/images.py scan --major $*
publish-mariadb-%:
	$(PYTHON) tools/images.py publish --major $*
