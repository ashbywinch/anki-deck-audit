# Makefile for anki-deck-audit — build/release entry point
#
# CHANGE: `<pkg>` -> your package name; add build/release targets below the
# `clean` target (keep them behind `deps`, never `install-hooks`).
# Operational tooling belongs in the CLI (`uv run anki-deck-audit --help`),
# not here.
#
# DO NOT CHANGE:
# - SHELL + .SHELLFLAGS (the shell pin): make's default /bin/sh is dash on
#   Debian/Ubuntu — including the CI runners — and dash has no `pipefail`.
#   Without the pin, a recipe with bash-isms passes on macOS and dies on CI
#   with "Illegal option -o pipefail".
# - `deps` never depends on `install-hooks`: a hook that calls `make check`
#   would re-copy/refuse the very hook file — the pre-push deadlock.
# - `check` = lint-check + typecheck, the single gate CI and pre-push both run.
# - `clean` never touches user data (only .venv + generated reports).

SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c

.PHONY: help setup deps uv-sync install-hooks install-lucidlint lucidlint test test-e2e check lint lint-check lint-github typecheck typecheck-update-baseline format coverage clean

# Tool paths. uv is the package manager (installs itself if missing).
PYTHON := .venv/bin/python
UV := $(shell command -v uv 2>/dev/null || echo $(HOME)/.local/bin/uv)
RUFF := .venv/bin/ruff
PYTEST := .venv/bin/pytest

# lucidlint is a self-contained release bundle, not a pip dependency: the
# pinned binary keeps CI and the developer on the same scanner. The bundle
# lives in the gitignored .tools/ tree; the version marker is written only
# after the SHA256SUMS check passes, so a stale bundle from an earlier pin
# is detected and replaced instead of silently gate-keeping the wrong rules.
LUCIDLINT_VERSION ?= 0.10.0
LUCIDLINT_ARCH ?= x86_64-unknown-linux-musl
LUCIDLINT_DIR := .tools/lucidlint
LUCIDLINT_BUNDLE := $(LUCIDLINT_DIR)/lucidlint.py
LUCIDLINT_VERSION_FILE := $(LUCIDLINT_DIR)/version.txt

# Colors
GREEN := \033[0;32m
YELLOW := \033[1;33m
RED := \033[0;31m
NC := \033[0m

help:
	@echo "Available build commands:"
	@echo "  make setup        Create venv, install deps + hooks, ensure .env exists"
	@echo "  make check        Lint + typecheck — the gate CI and the pre-push hook run"
	@echo "  make test         Run tests (lint + typecheck gate)"
	@echo "  make lint         Check code quality"
	@echo "  make format       Auto-fix formatting issues"
	@echo "  make coverage     Run tests with coverage report"
	@echo "  make lucidlint    Run the pinned code-health gate (no baseline)"
	@echo "  make clean        Remove .venv and generated files"
	@echo ""
	@echo "Operational commands live in the CLI:"
	@echo "  uv run anki-deck-audit --help"

setup: deps install-hooks install-lucidlint
	@[ -f .env ] || cp .env.example .env
	@echo -e "${GREEN}✓ Setup complete${NC}"

# What the CHECK targets actually need — no hook machinery. A check must
# never depend on install-hooks (see the deadlock note at the top).
deps: uv-sync

uv-sync:
	@$(UV) --version >/dev/null 2>&1 || curl -LsSf https://astral.sh/uv/install.sh | sh
	@$(UV) sync

install-hooks:
	@mkdir -p .git/hooks
	@for hook in pre-commit pre-push; do \
		if [ -f .git/hooks/$$hook ] && ! cmp -s scripts/$$hook .git/hooks/$$hook; then \
			echo "${YELLOW}Overwriting an existing $$hook hook (scripts/ is the single source of truth — re-run after pulling updates, as the hook headers say)${NC}"; \
		fi; \
		cp scripts/$$hook .git/hooks/$$hook; \
		chmod +x .git/hooks/$$hook; \
	done
	@echo -e "${GREEN}✓ Hooks installed (pre-commit: lint + gitleaks; pre-push: make check)${NC}"

# lucidlint is pinned to a release, not a dev dependency. The version marker
# is authoritative: a bundle whose marker matches the pin IS the pinned
# scanner; anything else is re-downloaded (a stale bundle silently runs an
# old rule set — the failure mode this marker exists to prevent).
install-lucidlint:
	@if [ "$$(cat $(LUCIDLINT_VERSION_FILE) 2>/dev/null)" = "$(LUCIDLINT_VERSION)" ]; then \
	  echo "lucidlint $(LUCIDLINT_VERSION) already provisioned"; \
	else \
	  echo "provisioning lucidlint $(LUCIDLINT_VERSION)"; \
	  rm -rf $(LUCIDLINT_DIR); \
	  mkdir -p $(LUCIDLINT_DIR); \
	  curl -fsSLo $(LUCIDLINT_DIR)/lucidlint-v$(LUCIDLINT_VERSION)-$(LUCIDLINT_ARCH).tar.gz \
	    https://github.com/ashbywinch/lucidlint/releases/download/v$(LUCIDLINT_VERSION)/lucidlint-v$(LUCIDLINT_VERSION)-$(LUCIDLINT_ARCH).tar.gz; \
	  curl -fsSLo $(LUCIDLINT_DIR)/SHA256SUMS \
	    https://github.com/ashbywinch/lucidlint/releases/download/v$(LUCIDLINT_VERSION)/SHA256SUMS; \
	  (cd $(LUCIDLINT_DIR) && grep "lucidlint-v$(LUCIDLINT_VERSION)-$(LUCIDLINT_ARCH).tar.gz" SHA256SUMS | sha256sum --check --status); \
	  tar -xzf $(LUCIDLINT_DIR)/lucidlint-v$(LUCIDLINT_VERSION)-$(LUCIDLINT_ARCH).tar.gz -C $(LUCIDLINT_DIR) --strip-components=1; \
	  rm -f $(LUCIDLINT_DIR)/lucidlint-v$(LUCIDLINT_VERSION)-$(LUCIDLINT_ARCH).tar.gz $(LUCIDLINT_DIR)/SHA256SUMS; \
	  echo "$(LUCIDLINT_VERSION)" > $(LUCIDLINT_VERSION_FILE); \
	fi

# The gate has no baseline: every finding is work to do. --warn keeps the
# scanner's exit out of the decision, so the summary below is the single
# source of truth (a scanner crash still fails the first line loudly).
lucidlint: install-lucidlint
	@$(PYTHON) $(LUCIDLINT_BUNDLE) --repo . --warn --json > $(LUCIDLINT_DIR)/.last.json
	@$(PYTHON) -c 'import json, sys; d = json.load(open(sys.argv[1])); a = d["actions"]; f = sum(x["severity"] == "fail" for x in a); w = len(a) - f; print(f"lucidlint: {len(a)} finding(s) — {f} fail, {w} warn" if a else "lucidlint: clean"); sys.exit(1 if a else 0)' $(LUCIDLINT_DIR)/.last.json

# The exact gate a push must pass — run identically by CI and the pre-push
# hook (single source of truth; no test run — too slow for a hook, and CI's
# `make test` already includes these).
check: deps lint-check typecheck lucidlint

test: deps lint-check typecheck lucidlint
	@$(PYTEST) tests/ -q --tb=short

test-e2e: deps lint-check
	@$(PYTEST) tests/e2e/ -m e2e -q

coverage: deps
	@$(UV) run coverage run -m pytest tests/ -q --tb=short
	@$(UV) run coverage report -m
	@$(UV) run coverage xml
	@$(UV) run coverage html
	@echo -e "${GREEN}Coverage report: htmlcov/index.html${NC}"

lint: deps lint-check

lint-check: deps  # Shared with the pre-commit hook — single source of truth for the lint scope
	@$(RUFF) check anki_deck_audit/ tests/

lint-github: deps   # CI only: findings surface as PR annotations
	@$(RUFF) check anki_deck_audit/ tests/ --output-format=github

# pyrefly + BOTH-direction baseline lock (new errors AND stale entries fail)
typecheck: deps
	@$(PYTHON) scripts/pyrefly-lock.py check --pyrefly-config pyrefly.toml

# After a deliberate diagnostic change, commit the refresh
typecheck-update-baseline: deps
	@$(PYTHON) scripts/pyrefly-lock.py update-baseline --pyrefly-config pyrefly.toml

format: setup
	@$(RUFF) check --fix anki_deck_audit/ tests/
	@$(RUFF) format anki_deck_audit/ tests/

clean:
	@rm -rf .venv htmlcov/
	@rm -f .coverage coverage.xml
	@find . -type d -name "__pycache__" -exec rm -rf {} + 2>/dev/null || true
	@find . -type f -name "*.pyc" -delete
