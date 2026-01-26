.PHONY: up up\:obs down logs ps lint format test

up:
	docker compose up --build -d

up\:obs:
	docker compose --profile obs up --build -d

down:
	docker compose down -v

logs:
	docker compose logs -f --tail=100

ps:
	docker compose ps

lint:
	uv run ruff check .

format:
	uv run ruff format .

test:
	uv run pytest -q -vv
