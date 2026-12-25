.PHONY: help install paper prepare benchmark stats equity latency check manifest clean

help:
	@echo "Targets: install paper prepare benchmark stats equity latency check manifest clean"

install:
	pip install -r requirements.txt

paper:
	cd paper && pdflatex -interaction=nonstopmode manuscript.tex && bibtex manuscript && pdflatex -interaction=nonstopmode manuscript.tex && pdflatex -interaction=nonstopmode manuscript.tex

prepare:
	python code/scripts/prepare_benchmark.py

benchmark:
	python code/scripts/run_benchmark.py --limit 100

stats:
	python code/scripts/compute_stats.py

equity:
	python code/scripts/multiparty_stress_test.py

latency:
	python code/scripts/latency_from_records.py

check:
	python -m py_compile code/scripts/*.py code/vr_chatroom/*.py code/vr_chatroom/agents/*.py
	python -m pytest -q

manifest:
	find . -type f -not -path './.git/*' -not -name 'SHA256SUMS' -print0 | sort -z | xargs -0 sha256sum > SHA256SUMS

clean:
	find . -type d -name '__pycache__' -prune -exec rm -rf {} +
