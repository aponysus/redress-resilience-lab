.PHONY: up up\:obs down logs ps lint format test m05-defer-crashproof demo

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

m05-defer-crashproof:
	docker compose up -d --build worker
	./scripts/m05_defer_crashproof.sh

demo:
	uv run rrlab demo $(if $(NAME),$(NAME),$(word 2,$(MAKECMDGOALS)))

%:
	@:
