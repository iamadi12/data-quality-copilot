setup:
	cd backend && pip install -e ".[dev]"
	cd frontend && npm ci

run:
	cd frontend && npm run build
	cd backend && python -m uvicorn --factory app.main:create_app --port 8000

test:
	cd backend && ruff check . && python -m pytest -q

eval:
	cd backend && python -m evals.run

.PHONY: setup run test eval
