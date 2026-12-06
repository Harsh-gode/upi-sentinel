.PHONY: install data train rings pipeline serve dashboard replay test docker clean

install:
	pip install -r requirements.txt
	cd dashboard && npm install

data:
	python -m sentinel.simulator

train:
	python -m sentinel.model

rings:
	python -m sentinel.graph

pipeline: data train rings

serve:
	uvicorn sentinel.api:app --port 8000

dashboard:
	cd dashboard && npm run dev

replay:
	python scripts/replay.py --limit 20000

test:
	pytest -q
	cd dashboard && npm run lint

docker:
	docker compose up --build

clean:
	rm -f data/*.csv artifacts/*.json
