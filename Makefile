.PHONY: all test experiments clean

all: test experiments

# ─── Tests ─────────────────────────────────────────────────────────────────────

test: test-python test-go test-rust test-node

test-python:
	@echo "=== Python tests ==="
	cd python && pip install -e ".[dev]" -q && pytest -q

test-go:
	@echo "=== Go tests ==="
	cd go && go test ./rpaxos/ -v

test-rust:
	@echo "=== Rust tests ==="
	cd rust && cargo test

test-node:
	@echo "=== Node.js tests ==="
	cd node && node --test tests/test_all.js

# ─── Experiments ───────────────────────────────────────────────────────────────

experiments: python/plots
	@echo "=== Running all experiments ==="
	cd python && python3 experiments/exp1_metadata_budget.py
	cd python && python3 experiments/exp2_rollback_disruption.py
	cd python && python3 experiments/exp3_throughput_curve.py
	cd python && python3 experiments/exp4_fingerprint_tradeoff.py
	cd python && python3 experiments/exp5_latency_impact.py
	@echo ""
	@echo "Done. Plots in python/plots/"

python/plots:
	mkdir -p python/plots python/results

# ─── Cleanup ───────────────────────────────────────────────────────────────────

clean:
	rm -rf python/plots/*.png python/plots/*.pdf python/results/*.json
	rm -rf python/.pytest_cache python/__pycache__
	rm -rf rust/target
	rm -rf python/*.egg-info
