.PHONY: up up\:obs down logs ps lint format test m05-defer-crashproof demo migrate

up:
	docker compose up --build -d
	$(MAKE) migrate

up\:obs:
	docker compose --profile obs up --build -d
	$(MAKE) migrate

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

m05-defer-crashproof:
	uv run rrlab demo defer-crashproof --mode compare

migrate:
	./scripts/migrate.sh

demo:
	uv run rrlab demo $(if $(NAME),$(NAME),$(word 2,$(MAKECMDGOALS)))

%:
	@:
