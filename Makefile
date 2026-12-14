# Developer entry points. weedduet itself needs no build: bin/weedduet is the whole tool.
#
#   make lint               syntax of the tool and the scripts; shellcheck if it is installed
#   make test               all failure scenarios (two SeaweedFS nodes as containers on this machine)
#   make test T="t01 t03"   only these scenarios
#   make version            the versions a bug report needs
#   make bundle             save the image and the tool into ./weedduet-bundle for servers without internet
#   make clean              remove what an interrupted test run left behind
#
# The runtime is Podman, or Docker where there is no Podman; WEEDDUET_RUNTIME=docker forces Docker.

SHELL := /bin/bash
SCRIPTS := $(wildcard test/*.sh)
RUNTIME := $(or $(WEEDDUET_RUNTIME),$(shell command -v podman >/dev/null 2>&1 && echo podman || echo docker))

.PHONY: lint unit test version bundle clean

lint:
	python3 -m py_compile bin/weedduet
	@for f in $(SCRIPTS); do echo "bash -n $$f"; bash -n "$$f" || exit 1; done
	@if command -v shellcheck >/dev/null 2>&1; then \
	  echo "shellcheck -S warning $(SCRIPTS)"; shellcheck -S warning $(SCRIPTS); \
	elif [ -n "$(STRICT)" ]; then \
	  echo "shellcheck not found (STRICT is set)" >&2; exit 1; \
	else \
	  echo "shellcheck not found: skipped"; \
	fi

unit:
	python3 test/test_operations.py

test: unit
	test/scenarios.sh $(T)

version:
	@WEEDDUET_RUNTIME=$(RUNTIME) python3 bin/weedduet version

bundle:
	WEEDDUET_RUNTIME=$(RUNTIME) python3 bin/weedduet bundle --out weedduet-bundle

# Only the rig's own containers (wd-a, wd-b and their sync containers), volumes and networks.
clean:
	@. test/lib.sh && rig_down && echo "removed the test containers, volumes and networks"
	rm -rf bin/__pycache__
