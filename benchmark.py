#!/usr/bin/env python3
"""
Benchmark script for MyRedis server.

Measures:
- Throughput (requests/sec)
- Latency (P50, P95, P99)
- Scalability under concurrency

Usage:
    python benchmark.py --host 127.0.0.1 --port 6380 --clients 10 --requests 1000
    python benchmark.py --mode mixed --clients 50
"""
import asyncio
import time
import statistics
import argparse
import sys
from typing import List, Tuple, Dict, Any
from src.protocol import RESPProtocol

HOST = "127.0.0.1"
PORT = 6380


class BenchmarkClient:
    """A single client that sends commands and measures latency."""

    def __init__(self, host: str, port: int, protocol: RESPProtocol):
        self.host = host
        self.port = port
        self.protocol = protocol
        self.reader = None
        self.writer = None

    async def send_command(self, command: list) -> Tuple[float, Any]:
        """Send a command and return (latency_seconds, response).

        Uses one connection for all of this client's requests, like a real
        Redis client. (Opening a new connection per request measured
        connection setup, not the server, and ran Windows out of ports.)
        """
        if self.writer is None:
            self.reader, self.writer = await asyncio.open_connection(self.host, self.port)

        start = time.perf_counter()
        self.writer.write(self.protocol.encode_command(command))
        await self.writer.drain()
        response = await self.protocol.parse_value(self.reader)
        end = time.perf_counter()
        return end - start, response

    async def close(self) -> None:
        if self.writer is not None:
            self.writer.close()
            await self.writer.wait_closed()
            self.writer = None


class Benchmark:
    """Runs benchmarks and reports results."""

    def __init__(
        self,
        host: str = HOST,
        port: int = PORT,
        clients: int = 10,
        requests_per_client: int = 100,
        mode: str = "set",
    ):
        self.host = host
        self.port = port
        self.clients = clients
        self.requests_per_client = requests_per_client
        self.mode = mode
        self.protocol = RESPProtocol()
        self.errors = 0

    def _get_command(self, i: int) -> list:
        """Generate a command based on the benchmark mode."""
        key = f"bench:key:{i % 1000}"
        value = f"value:{i}"

        if self.mode == "set":
            return [b"SET", key.encode(), value.encode()]
        elif self.mode == "get":
            return [b"GET", key.encode()]
        elif self.mode == "mixed":
            if i % 2 == 0:
                return [b"SET", key.encode(), value.encode()]
            else:
                return [b"GET", key.encode()]
        elif self.mode == "ping":
            return [b"PING"]
        else:
            raise ValueError(f"Unknown mode: {self.mode}")

    async def _run_client(self, client_id: int) -> List[float]:
        """Run a single client workload and return latencies."""
        client = BenchmarkClient(self.host, self.port, self.protocol)
        latencies = []

        try:
            for i in range(self.requests_per_client):
                command = self._get_command(i)
                try:
                    latency, response = await client.send_command(command)
                    latencies.append(latency)
                except Exception as e:
                    self.errors += 1
                    print(f"Client {client_id} error: {e}")
        finally:
            await client.close()

        return latencies

    async def run(self) -> Dict[str, Any]:
        """Run the benchmark and return results."""
        print(f"\n{'='*60}")
        print(f"Running benchmark: {self.mode.upper()} mode")
        print(f"  Clients: {self.clients}")
        print(f"  Requests per client: {self.requests_per_client}")
        print(f"  Total requests: {self.clients * self.requests_per_client}")
        print(f"{'='*60}\n")

        self.errors = 0
        start_time = time.perf_counter()

        # Run all clients concurrently
        tasks = []
        for client_id in range(self.clients):
            tasks.append(self._run_client(client_id))

        all_latencies = await asyncio.gather(*tasks)

        end_time = time.perf_counter()
        total_duration = end_time - start_time

        # Flatten latencies
        all_latencies_flat = [lat for sublist in all_latencies for lat in sublist]

        # Calculate statistics
        if all_latencies_flat:
            sorted_latencies = sorted(all_latencies_flat)
            total_requests = len(sorted_latencies)
            total_time = sum(sorted_latencies)

            p50 = statistics.median(sorted_latencies)
            p95 = sorted_latencies[int(len(sorted_latencies) * 0.95)]
            p99 = sorted_latencies[int(len(sorted_latencies) * 0.99)]
            p999 = sorted_latencies[int(len(sorted_latencies) * 0.999)] if len(sorted_latencies) > 1000 else p99
            min_lat = min(sorted_latencies)
            max_lat = max(sorted_latencies)
            avg_lat = total_time / total_requests if total_requests > 0 else 0
        else:
            total_requests = 0
            p50 = p95 = p99 = p999 = min_lat = max_lat = avg_lat = 0

        # Throughput
        throughput = total_requests / total_duration if total_duration > 0 else 0

        return {
            "mode": self.mode,
            "clients": self.clients,
            "requests_per_client": self.requests_per_client,
            "total_requests": total_requests,
            "errors": self.errors,
            "total_duration": total_duration,
            "throughput": throughput,
            "p50": p50,
            "p95": p95,
            "p99": p99,
            "p999": p999,
            "min": min_lat,
            "max": max_lat,
            "avg": avg_lat,
        }


def print_results(results: Dict[str, Any]) -> None:
    """Print benchmark results in a human‑readable format."""
    print("\n" + "=" * 60)
    print("BENCHMARK RESULTS")
    print("=" * 60)

    print(f"\n📊 Overview:")
    print(f"  Mode:              {results['mode'].upper()}")
    print(f"  Clients:           {results['clients']}")
    print(f"  Total Requests:    {results['total_requests']}")
    print(f"  Failed Requests:   {results.get('errors', 0)}")
    print(f"  Total Duration:    {results['total_duration']:.2f}s")

    print(f"\n📈 Throughput:")
    print(f"  Requests/sec:      {results['throughput']:.2f}")

    print(f"\n⏱️  Latency (seconds):")
    print(f"  Min:               {results['min']:.6f}")
    print(f"  Avg:               {results['avg']:.6f}")
    print(f"  P50 (median):      {results['p50']:.6f}")
    print(f"  P95:               {results['p95']:.6f}")
    print(f"  P99:               {results['p99']:.6f}")
    print(f"  P99.9:             {results['p999']:.6f}")
    print(f"  Max:               {results['max']:.6f}")

    print("\n" + "=" * 60)


async def main():
    parser = argparse.ArgumentParser(description="Benchmark MyRedis server")
    parser.add_argument("--host", default=HOST, help="Server host")
    parser.add_argument("--port", type=int, default=PORT, help="Server port")
    parser.add_argument("--clients", type=int, default=10, help="Number of concurrent clients")
    parser.add_argument("--requests", type=int, default=100, help="Requests per client")
    parser.add_argument(
        "--mode",
        choices=["set", "get", "mixed", "ping"],
        default="mixed",
        help="Benchmark mode",
    )

    args = parser.parse_args()

    # Warm-up: ensure server is running
    try:
        reader, writer = await asyncio.open_connection(args.host, args.port)
        writer.close()
        await writer.wait_closed()
    except Exception as e:
        print(f"❌ Cannot connect to server at {args.host}:{args.port}")
        print(f"   Error: {e}")
        print("   Make sure the server is running.")
        sys.exit(1)

    print(f"✅ Connected to {args.host}:{args.port}")

    benchmark = Benchmark(
        host=args.host,
        port=args.port,
        clients=args.clients,
        requests_per_client=args.requests,
        mode=args.mode,
    )

    results = await benchmark.run()
    print_results(results)


if __name__ == "__main__":
    asyncio.run(main())