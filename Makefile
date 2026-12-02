PYTHON ?= python3
export PYTHONPATH := src

.PHONY: test validate info pilot report clean

test:
	$(PYTHON) -m unittest discover -s tests -t . -v

validate:
	bin/topduel validate-data --patch 15.24.1

info:
	bin/topduel info --patch 15.24.1

pilot:
	bin/topduel matchups --patch 15.24.1 --level 1-20 --pool pilot --budget fast \
		--out results/pilot_1_20.json --html results/report.html

report:
	bin/topduel report --input results/pilot_1_20.json --out results/report.html

clean:
	find . -type d -name __pycache__ -prune -exec rm -rf {} +
	rm -f results/results.sqlite
	rm -rf results/logs
