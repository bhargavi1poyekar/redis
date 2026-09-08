#!/usr/bin/env python3
"""
Full benchmark suite: runs multiple modes and concurrency levels.
Saves results to benchmark_results/ directory.
"""
import asyncio
import json
import os
import time
from datetime import datetime
from benchmark import Benchmark, print_results


MODES = ["set", "get", "mixed", "ping"]
CLIENT_LEVELS = [1, 5, 10, 25]
REQUESTS_PER_CLIENT = 100


async def run_suite():
    results_dir = "benchmark_results"
    os.makedirs(results_dir, exist_ok=True)

    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    all_results = []

    for mode in MODES:
        for clients in CLIENT_LEVELS:
            print(f"\n\n{'#' * 80}")
            print(f"# Running: mode={mode}, clients={clients}")
            print(f"{'#' * 80}")

            benchmark = Benchmark(
                clients=clients,
                requests_per_client=REQUESTS_PER_CLIENT,
                mode=mode,
            )

            results = await benchmark.run()
            results["timestamp"] = timestamp
            all_results.append(results)

            # Save intermediate results
            with open(f"{results_dir}/result_{timestamp}_{mode}_{clients}.json", "w") as f:
                json.dump(results, f, indent=2)

            print_results(results)

    # Save summary
    summary_path = f"{results_dir}/summary_{timestamp}.json"
    with open(summary_path, "w") as f:
        json.dump(all_results, f, indent=2)

    print(f"\n✅ All results saved to {results_dir}/")
    print(f"   Summary: {summary_path}")


if __name__ == "__main__":
    asyncio.run(run_suite())