# Shortcuts. Everything runs in Docker; nothing is installed on your machine.
.PHONY: help build up send send-test test notebooks notebooks-stop bot bot-stop bot-logs bot-eval logs down clean

# Options for `make send` and `make up`, passed to the scripts through the environment.
export TO LAT LON

help:
	@echo "make up              start Mailpit (inbox: http://localhost:8025) and the daily scheduler;"
	@echo "                       asks for the daily email's address (Enter = no daily email)"
	@echo "                       without the question:  make up TO=you@example.com"
	@echo "make send            send one weather email now; asks for the email address"
	@echo "                       without the question:  make send TO=you@example.com"
	@echo "                       another place:         make send TO=you@example.com LAT=51.5 LON=-0.12"
	@echo "make send-test       send one to the local test inbox only (ignores .env), never a real email"
	@echo "make test            run the tests"
	@echo "make notebooks       start JupyterLab on http://localhost:8890/lab?token=weather"
	@echo "make notebooks-stop  stop JupyterLab"
	@echo "make bot             start the weather chat bot and its local model on http://localhost:8891"
	@echo "make bot-stop        stop the bot and the model server (keeps the downloaded model)"
	@echo "make bot-logs        follow the bot logs"
	@echo "make bot-eval        ask the running bot a set of test questions and report pass/fail"
	@echo "make logs            follow the scheduler logs"
	@echo "make down            stop everything (keeps the 'already sent today' volume)"
	@echo "make clean           remove this project's containers, volumes, network and images"

build:
	docker compose build

up:
	@bash scripts/up.sh

send:
	@bash scripts/send.sh

# An empty env file means the defaults: Open-Meteo and the Mailpit inbox.
send-test:
	docker compose --env-file /dev/null run --rm --build job --to demo@example.com
	@echo "Read it at http://localhost:8025"

test:
	docker compose run --rm --build test

notebooks:
	docker compose --profile notebooks up -d --build jupyter
	@echo "JupyterLab: http://localhost:8890/lab?token=weather   (token: JUPYTER_TOKEN, default 'weather')"

notebooks-stop:
	docker compose --profile notebooks stop jupyter

bot:
	docker compose --profile bot up -d --build bot
	@echo "Weather bot: http://localhost:8891   (the first start downloads about 8.5 GB: model server and model)"

bot-stop:
	docker compose --profile bot stop bot ollama

bot-logs:
	docker compose --profile bot logs -f bot

bot-eval:
	docker compose --profile bot exec bot python -m weather_bot.evaluate

logs:
	docker compose logs -f scheduler

down:
	docker compose --profile "*" down

clean:
	bash scripts/cleanup.sh
