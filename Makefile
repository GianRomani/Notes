.PHONY: check test critic agentshield

check:
	uvx pre-commit run --all-files
	uv run python scripts/check_links.py --changed-since main
	uv run python scripts/check_vault_style.py --changed-since main

test:
	@if [ -d "tests" ]; then uv run pytest -q --tb=short --no-header; else echo "No tests/ directory."; fi

critic:
	@if command -v critic-review.py >/dev/null 2>&1; then \
		critic-review.py --base main --avoid-vendor gemini; \
	else \
		python3 ~/code/system/critic-review.py --base main --avoid-vendor gemini; \
	fi

agentshield:
	@if command -v agentshield-check.sh >/dev/null 2>&1; then \
		agentshield-check.sh .; \
	else \
		~/code/system/agentshield-check.sh .; \
	fi
