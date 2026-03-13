SHELL := /bin/bash

.PHONY: setup-linux run-linux docker-build docker-up

setup-linux:
	bash ./setup_linux.sh

run-linux:
	bash ./run_linux.sh

docker-build:
	docker compose build

docker-up:
	docker compose up --build
