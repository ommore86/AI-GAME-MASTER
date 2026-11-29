.PHONY: run test eval

PYTHON ?= python

run:
	$(PYTHON) -m uvicorn app.main:app --host 0.0.0.0 --port 8000

test:
	MOCK_LLM=1 $(PYTHON) -m pytest -q

eval:
	$(PYTHON) -m eval.run_eval

