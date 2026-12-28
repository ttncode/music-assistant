SHELL := bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help
.DELETE_ON_ERROR:
MAKEFLAGS += --warn-undefined-variables --no-builtin-rules

NPM ?= npm
NGROK ?= ngrok
# Relative to api/
PYTEST ?= .venv/bin/pytest

##@ General

.PHONY: help
help: ## Show available targets
	@[ -t 1 ] && [ -z "$${NO_COLOR:-}" ] && [ "$${TERM:-}" != dumb ] && color=1 || color=0; \
	awk -v color=$$color ' \
		BEGIN { FS = ":.*## "; if (color) { bold = "\033[1m"; cyan = "\033[36m"; reset = "\033[0m" } \
		        printf "Usage: make %s<target>%s\n", cyan, reset } \
		/^##@/ { printf "\n%s%s%s\n", bold, substr($$0, 5), reset } \
		/^[a-zA-Z0-9_-]+:.*## / { printf "  %s%-16s%s %s\n", cyan, $$1, reset, $$2 } \
	' $(MAKEFILE_LIST)

##@ Containers

.PHONY: up
up: ## Build and start the containers
	docker compose up -d --build

.PHONY: down
down: ## Stop the containers
	docker compose down

.PHONY: restart
restart: ## Restart the containers
	docker compose restart

.PHONY: logs
logs: ## Follow the app logs
	docker compose logs -f app

##@ Development

.PHONY: dev
dev: web ## Start with the local web/dist mounted
	docker compose -f docker-compose.yml -f docker-compose.dev.yml up -d --build

.PHONY: web
web: ## Build the web frontend
	cd web && $(NPM) install && $(NPM) run build

.PHONY: test
test: ## Run the API pytest suite
	cd api && PYTHONPATH=. $(PYTEST) tests/ -q

.PHONY: tunnel
tunnel: ## Expose http://localhost:8000 through ngrok
	$(NGROK) http 8000

##@ Cleanup

# Runs in a container because the MP3s are root-owned on the host. Deletes only
# server downloads (MP3s recorded in .<hash>.done sidecars, as remove_song_files
# does); /data (songs, devices, download history) and untracked files are kept.
.PHONY: clean-songs
clean-songs: ## Delete server-downloaded songs in /music (asks first)
	@read -p "Delete all server-downloaded songs in /music? [y/N] " ans && [ "$$ans" = y ]
	docker compose run --rm --no-deps app sh -c '\
		find /music -type f -name ".*.done" -exec sh -c '\''for s; do \
			mp3=$$(cat "$$s"); case "$$mp3" in /music/*) rm -f "$$mp3";; esac; rm -f "$$s"; \
		done'\'' sh {} + ; \
		find /music -mindepth 1 -type d -empty -delete'
