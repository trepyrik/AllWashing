.PHONY: up down logs test seed

up:
	docker compose up --build -d

down:
	docker compose down

logs:
	docker compose logs -f backend web

test:
	docker compose exec backend pytest

seed:
	docker compose exec backend python -m scripts.seed_demo
