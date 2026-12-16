.PHONY: run test stress demo legacy pages

run:
	python3 app.py

test:
	python3 -m unittest discover -s tests -v

stress:
	python3 tests/stress_test.py

demo:
	python3 scripts/seed_demo.py --reset

legacy:
	gcc -std=c11 -Wall -Wextra ticketsystem.c -o ticket_system

pages:
	python3 scripts/build_pages.py
