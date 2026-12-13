.PHONY: setup up down doctor verify eval-live backup restore-check openapi samples

setup:
	@bash scripts/setup.sh

up:
	@docker compose up -d postgres
	@docker compose run --rm migrate
	@docker compose up -d api worker
	@echo "Talent Market Scout is running at http://127.0.0.1:$${SCOUT_PORT:-8000}"

down:
	@docker compose down

doctor:
	@bash scripts/doctor.sh

verify:
	@bash scripts/verify.sh

eval-live:
	@bash scripts/eval_live.sh

backup:
	@bash scripts/backup.sh

restore-check:
	@bash scripts/restore_check.sh

openapi:
	@uv run python scripts/generate_openapi_ts.py

samples:
	@uv run scout samples
