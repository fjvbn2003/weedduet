# Developer entry points. weedduet itself needs no build: bin/weedduet is the whole tool.
#
#   make lint               syntax of the tool and the scripts; shellcheck if it is installed
#   make test               all failure scenarios (two SeaweedFS nodes as containers on this machine)
#   make test T="t01 t03"   only these scenarios
#   make routing            `serve` and examples/routing/ against two nodes, needs HAProxy and systemd for all parts
#   make compare            stop B on a native 001 cluster, then on two independent sites
#   make partition-names   strict t01 and t02 with dynamic peer DNS, including the known failure case
#   make partial            preview a 28-file gap after a partial transfer failure on SeaweedFS 3.85
#   make partial-restore    exercise the approved copy on a new disposable pair
#   make version            the versions a bug report needs
#   make bundle             save the image and the tool into ./weedduet-bundle for servers without internet
#   make clean              list retained runs, then use make clean RUN=<run-id>
#
# The runtime is Podman, or Docker where there is no Podman; WEEDDUET_RUNTIME=docker forces Docker.

SHELL := /bin/bash
SCRIPTS := $(wildcard test/*.sh)
RUNTIME := $(or $(WEEDDUET_RUNTIME),$(shell command -v podman >/dev/null 2>&1 && echo podman || echo docker))

.PHONY: lint unit test partition-names version bundle clean compare partial partial-restore routing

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
	python3 -B test/test_replay.py
	python3 test/test_operations.py
	python3 test/test_restore_missing.py
	python3 test/test_review_tree.py
	python3 test/test_s3.py
	python3 test/test_sandbox.py
	python3 test/test_compare_volumes.py
	python3 test/test_partial_transfer.py
	python3 -B test/test_serve.py
	python3 -B test/test_routing_examples.py

partition-names:
	WEEDDUET_TEST_PEERS=dns test/scenarios.sh t01 t02

partial:
	test/partial-transfer.sh

partial-restore:
	test/partial-transfer.sh --copy-fixture

compare:
	test/compare-volumes.sh

routing:
	test/routing.sh

test: unit
	test/scenarios.sh $(T)

version:
	@WEEDDUET_RUNTIME=$(RUNTIME) python3 bin/weedduet version

bundle:
	WEEDDUET_RUNTIME=$(RUNTIME) python3 bin/weedduet bundle --out weedduet-bundle

clean:
	python3 test/sandbox.py clean
