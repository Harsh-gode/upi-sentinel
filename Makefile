.PHONY: install data train rings forecast reports pipeline db serve dashboard lab notebook mcp replay test docker clean

DATABASE_URL ?= postgresql+psycopg://postgres@localhost:5432/sentinel

install:
	pip install -r requirements-dev.txt
	cd dashboard && npm install

data:
	python -m sentinel.simulator

train:
	python -m sentinel.model

rings:
	python -m sentinel.graph

forecast:
	python -m sentinel.forecast

reports:
	python -m sentinel.reports

# simulate -> train (NLP + XGBoost) -> rings -> regression forecast -> Excel / Power BI exports
pipeline: data train rings forecast reports

db:
	DATABASE_URL=$(DATABASE_URL) python -m sentinel.db init --load

serve:
	uvicorn sentinel.api:app --port 8000

dashboard:
	cd dashboard && npm run dev

lab:
	streamlit run lab/app.py

notebook:
	python notebooks/build_eda.py

mcp:
	python -m sentinel.copilot.mcp_server

replay:
	python scripts/replay.py --limit 20000

test:
	pytest -q
	cd dashboard && npm run lint

docker:
	docker compose up --build

clean:
	rm -f data/*.csv artifacts/*.json artifacts/*.joblib artifacts/*.csv.gz
