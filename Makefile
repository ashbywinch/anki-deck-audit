# Makefile for anki-deck-audit — single dev entry point
#
# CHANGE: `<pkg>` -> your package name; add project-specific targets below
# the `clean` target (keep them behind `deps`, never `install-hooks`).
#
# DO NOT CHANGE:
# - SHELL + .SHELLFLAGS (the shell pin): make's default /bin/sh is dash on
#   Debian/Ubuntu — including the CI runners — and dash has no `pipefail`.
#   Without the pin, a recipe with bash-isms passes on macOS and dies on CI
#   with "Illegal option -o pipefail" (houses 2026-08: #56/#57 CI failure).
# - `deps` never depends on `install-hooks`: a hook that calls `make check`
#   would re-copy/refuse the very hook file — the pre-push deadlock.
# - `check` = lint-check + typecheck, the single gate CI and pre-push both run.
# - `clean` never touches user data (only .venv + generated reports).

SHELL := /bin/bash
.SHELLFLAGS := -eu -o pipefail -c

.PHONY: help setup deps uv-sync install-hooks run audit weak-words low-words low-words-dry low-words-apply dictionary tatoeba improve-sentences fix-adjectives route-word-deck unsuspend-new-words mining-candidates mining-review mining-by-state mining-author mining-templates mining-fix mining-suspend mining-dedupe mining-dry mining-apply mining-verify anki-sync sentences-review sentences-dry sentences-apply test test-e2e check lint lint-check lint-github typecheck typecheck-update-baseline format coverage clean

# CHANGE: tool paths. uv is the package manager (installs itself if missing).
PYTHON := .venv/bin/python
UV := $(shell command -v uv 2>/dev/null || echo $(HOME)/.local/bin/uv)
RUFF := .venv/bin/ruff
PYTEST := .venv/bin/pytest

# Colors
GREEN := \033[0;32m
YELLOW := \033[1;33m
RED := \033[0;31m
NC := \033[0m

help:
	@echo "Available commands:"
	@echo "  ${GREEN}make setup${NC}        Create venv, install deps + pre-commit hooks, ensure .env exists"
	@echo "  ${GREEN}make check${NC}        Lint + typecheck — the gate CI and the pre-push hook run"
	@echo "  ${GREEN}make test${NC}         Run tests (lint + typecheck gate)"
	@echo "  ${GREEN}make weak-words${NC}    Rank the vocabulary notes the owner keeps failing"
	@echo "  ${GREEN}make low-words${NC}     Author sentences for active low-stability word cards"
	@echo "  ${GREEN}make low-words-apply DIR=...${NC}  Apply and suspend their listening word cards"
	@echo "  ${GREEN}make tatoeba${NC}      Download the Tatoeba Russian–English examples"
	@echo "  ${GREEN}make improve-sentences ARGS=...${NC}  Replace lazy examples with corpus sentences"
	@echo "  ${GREEN}make fix-adjectives ARGS=...${NC}   Use the first example's noun collocation"
	@echo "  ${GREEN}make route-word-deck ARGS=...${NC} Move stray sentence cards out of the word deck"
	@echo "  ${GREEN}make unsuspend-new-words${NC} Release never-seen suspended word cards"
	@echo "  ${GREEN}make dictionary${NC}    Download the OpenRussian stress/gloss tables"
	@echo "  ${GREEN}make mining-candidates${NC}  Classify mined words against the vocabulary deck"
	@echo "  ${GREEN}make mining-review FILE=...${NC}  Render the candidate list for review"
	@echo "  ${GREEN}make mining-by-state${NC}  Render candidates ordered by word-card interval"
	@echo "  ${GREEN}make mining-author ARGS=...${NC}  Author contrast sentences for candidates"
	@echo "  ${GREEN}make mining-templates${NC}  Update sentence templates to top-level TTS"
	@echo "  ${GREEN}make mining-fix FILE=...${NC}  Fill missing glosses / delete non-word notes"
	@echo "  ${GREEN}make mining-suspend${NC}   Suspend listening word cards (ARGS=--include-created for new GAP)"
	@echo "  ${GREEN}make mining-dedupe${NC}    Suspend new cards duplicating preexisting mined sentences"
	@echo "  ${GREEN}make mining-dry DIR=...${NC}      Validate an authored batch against the live collection"
	@echo "  ${GREEN}make mining-apply DIR=...${NC}    Write a batch and sync"
	@echo "  ${GREEN}make mining-verify FILE=...${NC}  Verify a manifest against the live collection"
	@echo "  ${GREEN}make anki-sync${NC}         Normal AnkiWeb sync (never a full sync)"
	@echo "  ${GREEN}make sentences-review DIR=...${NC}  Render a sentence batch for review"
	@echo "  ${GREEN}make sentences-dry DIR=...${NC}     Validate a batch against the live collection"
	@echo "  ${GREEN}make sentences-apply DIR=...${NC}   Write a batch and suspend the listening word cards"
	@echo "  ${GREEN}make lint${NC}         Check code quality"
	@echo "  ${GREEN}make format${NC}       Auto-fix formatting issues"
	@echo "  ${GREEN}make coverage${NC}     Run tests with coverage report"
	@echo "  ${GREEN}make clean${NC}        Remove .venv and generated files"

setup: deps install-hooks
	@[ -f .env ] || cp .env.example .env
	@echo "${GREEN}✓ Setup complete${NC}"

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
	@echo "${GREEN}✓ Hooks installed (pre-commit: lint + gitleaks; pre-push: make check)${NC}"

audit run: setup
	@$(UV) run --env-file .env python -m anki_deck_audit audit
weak-words: deps
	@$(UV) run --env-file .env python -m anki_deck_audit weak-words $(ARGS)

low-words: deps
	@$(UV) run --env-file .env python -m anki_deck_audit low-words $(ARGS)

low-words-dry: deps
	@$(UV) run --env-file .env python -m anki_deck_audit low-words-apply $(DIR) --dry-run $(ARGS)

low-words-apply: deps
	@$(UV) run --env-file .env python -m anki_deck_audit low-words-apply $(DIR) --sync $(ARGS)

# Stress/gloss tables for words the vocabulary deck has never seen.
dictionary: deps
	@$(PYTHON) scripts/fetch_dictionary.py $(or $(DIR),data/dictionary)

tatoeba: deps
	@$(PYTHON) scripts/fetch_tatoeba.py $(or $(DIR),data/tatoeba)

improve-sentences: deps
	@$(PYTHON) scripts/improve_sentences.py $(ARGS)

fix-adjectives: deps
	@$(PYTHON) scripts/fix_adjective_collocations.py $(SELECTION) $(OUT)

route-word-deck: deps
	@$(PYTHON) scripts/route_word_deck_sentences.py $(ARGS)

unsuspend-new-words: deps
	@$(PYTHON) scripts/unsuspend_new_words.py $(ARGS)

mining-candidates: deps
	@$(UV) run --env-file .env python -m anki_deck_audit mine-candidates $(ARGS)

# FILE is the candidate JSON; OUT is the markdown path.
mining-review: deps
	@$(PYTHON) scripts/render_mining.py $(or $(FILE),data/mining-candidates.json) $(or $(OUT),mining/candidates.md) $(or $(LIMIT),80)

mining-by-state: deps
	@$(PYTHON) scripts/render_mining_by_state.py $(or $(FILE),data/mining-candidates.json) $(or $(OUT),mining/candidates-by-state.md)

mining-author: deps
	@$(UV) run --env-file .env python -m anki_deck_audit mine-author $(ARGS)

mining-templates: deps
	@$(UV) run --env-file .env python -m anki_deck_audit mine-templates $(ARGS)

mining-fix: deps
	@$(UV) run --env-file .env python -m anki_deck_audit mine-fix $(or $(FILE),mining/2026-11-15-fixes.json) $(ARGS)

mining-suspend: deps
	@$(UV) run --env-file .env python -m anki_deck_audit mine-suspend $(ARGS)

mining-dedupe: deps
	@$(UV) run --env-file .env python -m anki_deck_audit mine-dedupe $(ARGS)

mining-dry: deps
	@$(UV) run --env-file .env python -m anki_deck_audit mine-apply $(DIR) --dry-run $(ARGS)

mining-apply: deps
	@$(UV) run --env-file .env python -m anki_deck_audit mine-apply $(DIR) --sync $(ARGS)

mining-verify: deps
	@$(PYTHON) scripts/verify_mining.py $(or $(FILE),data/applied/2026-11-15-mining.json) $(if $(FIXES),$(FIXES))

# Normal AnkiWeb sync only; a full sync is never forced.
anki-sync: deps
	@$(UV) run --env-file .env python -c "from anki_deck_audit.ankiconnect import AnkiConnect; AnkiConnect().sync(); print('normal AnkiWeb sync requested')"

# DIR is the batch directory, e.g. sentences/2026-11-15
sentences-review: deps
	@$(PYTHON) scripts/render_sentences.py $(DIR)

sentences-dry: deps
	@$(UV) run --env-file .env python -m anki_deck_audit fill-sentences $(DIR) --dry-run --suspend-words $(ARGS)

sentences-apply: deps
	@$(UV) run --env-file .env python -m anki_deck_audit fill-sentences $(DIR) --suspend-words $(ARGS)

proposal: deps
	@$(PYTHON) scripts/render_proposal.py proposals
import-proposals: deps
	@$(UV) run --env-file .env python -m anki_deck_audit import-proposal $$(ls -d proposals/*/ | sort | tail -1)
# The exact gate a push must pass — run identically by CI and the pre-push
# hook (single source of truth; no test run — too slow for a hook, and CI's
# `make test` already includes these).
check: deps lint-check typecheck

test: deps lint-check typecheck
	@$(PYTEST) tests/ -q --tb=short

test-e2e: deps lint-check
	@$(PYTEST) tests/e2e/ -m e2e -q

coverage: deps
	@$(UV) run coverage run -m pytest tests/ -q --tb=short
	@$(UV) run coverage report -m
	@$(UV) run coverage xml
	@$(UV) run coverage html
	@echo "${GREEN}Coverage report: htmlcov/index.html${NC}"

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
