# MyRedis – Redis-Compatible In-Memory Database Server

[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)
[![AsyncIO](https://img.shields.io/badge/asyncio-✔-green.svg)](https://docs.python.org/3/library/asyncio.html)
[![Tests](https://img.shields.io/badge/tests-120%20passing-brightgreen)](https://github.com/bhargavi1poyekar/redis)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)
[![Docker](https://img.shields.io/badge/docker-✔-blue.svg)](https://www.docker.com/)

**An educational, Redis-compatible in-memory database server built from scratch using Python and AsyncIO.**

This project demonstrates hands-on understanding of network programming, asynchronous I/O, protocol design, system architecture, data structures, persistence, pub/sub, eviction, monitoring, containerization, and performance benchmarking.

> **Note:** This is an educational Redis-compatible implementation, not a replacement for production Redis.

---

## 🚀 Why This Project?

Building a database server from scratch is a practical way to understand what happens underneath backend systems and caching infrastructure.

MyRedis covers:

- **TCP networking** – handling concurrent clients with non-blocking I/O.
- **RESP protocol** – streaming request/response parsing and encoding.
- **Async programming** – using Python `asyncio` for concurrent client handling.
- **In-memory storage** – strings, lists, sets, TTL, and expiration.
- **Command routing** – registry-based command dispatch.
- **Persistence** – Append-Only File (AOF) persistence and rewriting.
- **Pub/Sub** – real-time message broadcasting between clients.
- **LRU eviction** – memory-aware least-recently-used key eviction.
- **Monitoring** – command and server metrics through `INFO`.
- **Docker** – containerized deployment with security-oriented configuration.
- **Benchmarking** – throughput and latency measurement.



---

# Features

| Phase | Description | 
|---|---|
| 1 | TCP Server & Async I/O 
| 2 | RESP Protocol
| 3 | Core Commands (Strings) 
| 4 | TTL & Expiration 
| 5 | Data Structures (Lists & Sets) 
| 6 | Persistence (AOF) 
| 7 | Pub/Sub 
| 8 | AOF Rewrite (Manual + Auto) 
| 9 | LRU Eviction 
| 10 | Monitoring & Metrics 
| 11 | Docker 
| 12 | Benchmarking 

## Supported Commands

| Category | Commands |
|---|---|
| **Strings** | `SET`, `GET`, `DEL`, `EXISTS`, `INCR`, `DECR`, `MSET`, `MGET`, `PING` |
| **TTL** | `EXPIRE`, `PEXPIREAT`, `TTL` |
| **Lists** | `LPUSH`, `RPUSH`, `LPOP`, `RPOP`, `LRANGE` |
| **Sets** | `SADD`, `SREM`, `SMEMBERS`, `SISMEMBER` |
| **Pub/Sub** | `SUBSCRIBE`, `PUBLISH`, `UNSUBSCRIBE` |
| **Persistence** | `REWRITEAOF` |
| **Monitoring** | `INFO` |

---

# Technology Stack

| Component | Technology |
|---|---|
| Language | Python 3.9+ |
| I/O Framework | AsyncIO |
| Networking | TCP sockets via `asyncio.StreamReader` / `StreamWriter` |
| Protocol | RESP (REdis Serialization Protocol) |
| Testing | pytest, pytest-asyncio |
| Containerization | Docker / Docker Compose |
| Benchmarking | Custom Python benchmark scripts |
| Storage | Python in-memory data structures |
| Persistence | Append-Only File (AOF) |

---

# System Architecture

```text
                              ┌──────────────────────┐
                              │       Clients        │
                              │ redis-cli / apps     │
                              └──────────┬───────────┘
                                         │
                                  TCP / RESP
                                         │
                                         ▼
                         ┌────────────────────────────┐
                         │       RedisServer          │
                         │ asyncio TCP acceptor       │
                         │ concurrent client loops    │
                         └─────────────┬──────────────┘
                                       │
                                       ▼
                         ┌────────────────────────────┐
                         │       RESPProtocol         │
                         │ Decode → Command → Encode  │
                         └─────────────┬──────────────┘
                                       │
                                       ▼
                         ┌────────────────────────────┐
                         │      CommandHandler        │
                         │       Registry / Router    │
                         └───────┬─────────┬──────────┘
                                 │         │
                    ┌────────────┘         └────────────┐
                    ▼                                   ▼
          ┌───────────────────┐               ┌───────────────────┐
          │ String Commands   │               │ List / Set        │
          │ SET / GET / INCR  │               │ Commands          │
          └─────────┬─────────┘               └─────────┬─────────┘
                    │                                   │
                    └─────────────────┬─────────────────┘
                                      ▼
                         ┌────────────────────────────┐
                         │          Storage           │
                         │          Facade            │
                         └─────────────┬──────────────┘
                                       │
                    ┌──────────────────┼──────────────────┐
                    ▼                  ▼                  ▼
             ┌───────────┐     ┌────────────┐     ┌────────────┐
             │ DataStore │     │StringStore │     │List / Set  │
             │ Dict + TTL│     │ Operations │     │   Stores    │
             └─────┬─────┘     └────────────┘     └────────────┘
                   │
                   ├───────────────┐
                   ▼               ▼
          ┌────────────────┐  ┌─────────────────┐
          │ LRU Eviction   │  │ TTL / Expiration│
          │ Policy         │  │ Cleanup         │
          └────────────────┘  └─────────────────┘

                   ┌─────────────────────────────┐
                   │       Persistence           │
                   │ AOF Writer + AOF Rewrite    │
                   └──────────────┬──────────────┘
                                  │
                                  ▼
                             AOF File

                   ┌─────────────────────────────┐
                   │        Monitoring            │
                   │ MetricsCollector / INFO      │
                   └─────────────────────────────┘

                   ┌─────────────────────────────┐
                   │          Pub/Sub             │
                   │ Channel subscriptions       │
                   │ + message broadcasting      │
                   └─────────────────────────────┘
```

## Request Flow

```text
Client
  │
  │ TCP
  ▼
RedisServer
  │
  │ RESP bytes
  ▼
RESPProtocol
  │
  │ Parsed command
  ▼
CommandHandler
  │
  │ Dispatch
  ▼
Command implementation
  │
  ▼
Storage
  │
  ├── DataStore
  ├── TTL
  └── Eviction
  │
  ▼
Response encoded as RESP
  │
  ▼
Client
```

---

# Architecture Deep-Dive

## 1. RESP Protocol Layer

**File:** `src/protocol.py`

`RESPProtocol` converts raw TCP bytes into structured commands and encodes server responses back into RESP.

### Responsibilities

- Parse RESP commands.
- Encode server responses.
- Support streaming reads.
- Handle partial TCP packets.
- Parse nested RESP arrays.
- Separate command encoding from response encoding.

The implementation uses:

```python
reader.readexactly()
reader.readline()
```

These operations allow the coroutine to suspend while waiting for additional network data instead of blocking the event loop.

---

## 2. Storage Layer

**Directory:** `src/storage/`

The storage layer contains a low-level data store, type-specific stores, and a facade.

### `DataStore`

Responsible for:

- Maintaining the underlying dictionary.
- Storing values and expiration metadata.
- TTL handling.
- Expired-key cleanup.

### `StringStore`

Implements:

- `SET`
- `GET`
- `DEL`
- `EXISTS`
- `INCR`
- `DECR`
- `MSET`
- `MGET`

### `ListStore`

Implements:

- `LPUSH`
- `RPUSH`
- `LPOP`
- `RPOP`
- `LRANGE`

### `SetStore`

Implements:

- `SADD`
- `SREM`
- `SMEMBERS`
- `SISMEMBER`

Each type-specific store handles the operations associated with its data type and raises `TypeError` for incorrect type access.

### `Storage`

Acts as the facade over the individual stores, keeping command handlers independent of internal storage details.

---

# TTL & Expiration

Keys can have an expiration timestamp.

The system uses two mechanisms:

### Lazy expiration

When a key is accessed, its expiration state can be checked and an expired key removed.

### Background cleanup

The server periodically performs proactive cleanup of expired keys.

Current background cleanup interval:

```text
5 seconds
```

This combination prevents expired keys from remaining indefinitely while avoiding a full expiration scan on every command.

---

# 🗑️ LRU Eviction

**File:** `src/eviction.py`

MyRedis implements an LRU eviction policy using Python dictionary insertion ordering.

Conceptually:

```text
Oldest / Least Recently Used
              ↓
key1 → key2 → key3 → key4
                          ↑
                   Most Recently Used
```

When a key is accessed, its position is updated:

```text
Before:
key1 → key2 → key3

GET key1

After:
key2 → key3 → key1
```

When estimated memory exceeds the configured maximum, keys are removed starting from the least recently used entry.

### Memory accounting

Memory usage is estimated rather than attempting to reproduce Redis's allocator-level memory accounting.

Conceptually:

```text
estimated memory =
    key size
  + value size
  + estimated object overhead
```

### Eviction timing

For memory-increasing operations:

```text
Mutation
   ↓
Store the new data
   ↓
Update memory usage
   ↓
Check max memory
   ↓
Evict LRU keys if required
```

This allows the eviction policy to see the newly inserted or expanded data.

---

# Persistence

**File:** `src/persistence.py`

MyRedis uses an **Append-Only File (AOF)** for persistence.

Write commands are recorded so the in-memory state can be reconstructed after restart.

## Background Writer

An `asyncio.Queue` is used to decouple command processing from disk writes.

```text
Client
  │
  ▼
Write command
  │
  ├──────────────► Storage
  │
  └──────────────► asyncio.Queue
                         │
                         ▼
                    AOF Writer
                         │
                         ▼
                       Disk
```

This prevents normal command processing from synchronously waiting for every disk write.

---

# AOF Rewrite

Over time an AOF can become much larger than necessary because it contains command history rather than only the current state.

MyRedis supports:

- Manual `REWRITEAOF`
- Automatic AOF rewriting

Automatic rewriting is triggered based on:

- Minimum AOF size.
- Percentage growth from the previous rewrite.

Conceptually:

```text
Large AOF
   │
   │ REWRITEAOF
   ▼
Current in-memory state
   │
   ▼
Compact AOF
```

---

# Pub/Sub

MyRedis supports basic Redis-style publish/subscribe:

```text
SUBSCRIBE
PUBLISH
UNSUBSCRIBE
```

Conceptually:

```text
                ┌──────────────┐
                │  Publisher   │
                └──────┬───────┘
                       │
                  PUBLISH news
                       │
                       ▼
                ┌──────────────┐
                │   Pub/Sub    │
                │    Manager   │
                └───┬──────┬───┘
                    │      │
                    ▼      ▼
                 Client  Client
                   A       B
```

Clients subscribed to a channel receive published messages.

---

# Monitoring & Metrics

**File:** `src/metrics.py`

`MetricsCollector` tracks:

- Connected clients.
- Commands processed.
- Cache hits.
- Cache misses.
- Server uptime.
- Per-command call counts.

The `INFO` command exposes these metrics in a Redis-compatible multi-line format.

---

# Server & Async I/O

**File:** `src/server.py`

`RedisServer` accepts TCP connections and creates an asynchronous client loop for each connection.

```text
                    RedisServer
                         │
             ┌───────────┼───────────┐
             ▼           ▼           ▼
          Client 1    Client 2    Client 3
             │           │           │
          asyncio     asyncio     asyncio
          coroutine   coroutine   coroutine
```

The server also uses:

```python
await writer.drain()
```

to provide backpressure when writing responses.

---

# Command Routing

**Directory:** `src/commands/`

Commands are registered through a dictionary-based registry.

Conceptually:

```python
COMMANDS = {
    "GET": get_handler,
    "SET": set_handler,
    "LPUSH": lpush_handler,
    "SADD": sadd_handler,
}
```

The `CommandHandler`:

1. Receives a parsed command.
2. Looks up the command in the registry.
3. Dispatches it to the appropriate handler.
4. Returns the result to the server.

This makes adding commands easier without creating a large conditional chain.

---

# Project Structure

```text
redis/
│
├── src/
│   ├── __init__.py
│   ├── main.py
│   ├── server.py
│   ├── protocol.py
│   ├── pubsub.py
│   ├── persistence.py
│   ├── metrics.py
│   ├── eviction.py
│   │
│   ├── storage/
│   │   ├── __init__.py
│   │   ├── data_store.py
│   │   ├── string_store.py
│   │   ├── list_store.py
│   │   ├── set_store.py
│   │   └── storage.py
│   │
│   └── commands/
│       ├── __init__.py
│       ├── handler.py
│       ├── string_commands.py
│       ├── list_commands.py
│       └── set_commands.py
│
├── tests/
│   ├── __init__.py
│   ├── conftest.py
│   ├── test_protocol.py
│   ├── test_server.py
│   ├── test_storage.py
│   ├── test_commands.py
│   ├── test_ttl.py
│   ├── test_lists.py
│   ├── test_sets.py
│   ├── test_pubsub.py
│   ├── test_aof.py
│   ├── test_eviction.py
│   └── test_metrics.py
│
├── benchmark_results/
├── benchmark.py
├── benchmark_suit.py
├── requirements.txt
├── dockerfile
├── docker-compose.yml
├── .dockerignore
└── README.md
```

---

# Testing

The project uses:

- `pytest`
- `pytest-asyncio`

Run the complete test suite:

```bash
pytest -v tests/
```

The project currently targets:

```text
120 tests
```

Tests cover:

- RESP parsing and encoding.
- TCP server behavior.
- Storage operations.
- Command routing.
- TTL and expiration.
- Lists.
- Sets.
- Pub/Sub.
- AOF persistence.
- LRU eviction.
- Metrics.

---

# Getting Started

## Prerequisites

- Python 3.9+
- `pip`
- `venv` recommended
- Optional: Docker / Docker Compose
- Optional: `redis-cli` for compatibility testing

## Installation

```bash
git clone https://github.com/bhargavi1poyekar/redis.git
cd redis
```

### Linux / macOS

```bash
python -m venv venv
source venv/bin/activate
```

### Windows

```powershell
python -m venv venv
venv\Scripts\activate
```

Install dependencies:

```bash
pip install -r requirements.txt
```

---

#  Running the Server

```bash
python -m src.main
```

Example output:

```text
2026-... [INFO] src.server: MyRedis listening on 127.0.0.1:6380
2026-... [INFO] src.main: Server started. Press Ctrl+C to stop.
```

---

# Connecting with redis-cli

```bash
redis-cli -p 6380
```

Example:

```text
127.0.0.1:6380> PING
PONG

127.0.0.1:6380> SET foo bar
OK

127.0.0.1:6380> GET foo
"bar"

127.0.0.1:6380> LPUSH mylist a b c
(integer) 3

127.0.0.1:6380> LRANGE mylist 0 -1
1) "c"
2) "b"
3) "a"

127.0.0.1:6380> SADD myset x y z
(integer) 3

127.0.0.1:6380> SMEMBERS myset
1) "x"
2) "y"
3) "z"
```

---

# Docker

## Build

```bash
docker build -t myredis .
```

## Run

```bash
docker run -p 6380:6380 myredis
```

The image sets `MYREDIS_HOST=0.0.0.0`, so the server listens on all interfaces inside the container and the published port can reach it. Outside Docker it listens on `127.0.0.1` by default.

## Docker Compose

```bash
docker-compose up -d
```

View logs:

```bash
docker-compose logs -f
```

Stop:

```bash
docker-compose down
```

The AOF file is mounted as a volume so persisted data can survive container restarts.

---

# Benchmarking

## Single benchmark

```bash
python benchmark.py --mode mixed --clients 10 --requests 100
```

## Full benchmark suite

```bash
python benchmark_suit.py
```

Example (one real run: `--mode mixed --clients 10 --requests 100` against `python -m src.main` on a Windows laptop, 11 Dec 2026; a second run a few minutes later gave 2,395 requests/sec, so expect a lot of variation between runs):

```text
============================================================
BENCHMARK RESULTS
============================================================

Overview:
  Mode:              MIXED
  Clients:           10
  Total Requests:    1000
  Failed Requests:   0
  Total Duration:    0.19s

Throughput:
  Requests/sec:      5380.89

Latency (seconds):
  Min:               0.000738
  Avg:               0.001790
  P50 (median):      0.001655
  P95:               0.002553
  P99:               0.004341
  P99.9:             0.004341
  Max:               0.005827

============================================================
```

Each benchmark client keeps one connection open for all its requests, like a real Redis client.

Benchmark results can be stored under:

```text
benchmark_results/
```

---

# Engineering Concepts Demonstrated

### Networking

- TCP connections.
- Streaming data.
- Partial packet handling.
- Concurrent clients.
- Backpressure.

### Async Programming

- Python `asyncio`.
- Coroutines.
- Non-blocking I/O.
- Background tasks.
- Async queues.

### Data Structures

- Dictionaries.
- Lists.
- Sets.
- LRU ordering.
- TTL metadata.

### Database Concepts

- In-memory storage.
- Expiration.
- Persistence.
- Log rewriting.
- Memory limits.
- Eviction policies.

### Distributed-System Foundations

Although MyRedis is currently a single-node database, it provides a foundation for exploring:

- Caching.
- Client/server architecture.
- Pub/Sub.
- Persistence.
- Concurrency.
- Backpressure.
- Failure recovery.

---

# Example End-to-End Flow

A simple `SET` request illustrates how the components interact:

```text
redis-cli
   │
   │ SET user:1 Bhargavi
   ▼
TCP connection
   │
   ▼
RedisServer
   │
   ▼
RESPProtocol
   │
   │ ["SET", "user:1", "Bhargavi"]
   ▼
CommandHandler
   │
   ▼
StringCommands
   │
   ▼
Storage
   │
   ▼
StringStore
   │
   ▼
DataStore
   │
   ├── Store value
   │
   └── Update memory accounting
           │
           ▼
      EvictionPolicy
           │
           ├── Under limit → continue
           │
           └── Over limit → evict LRU keys
   │
   ▼
AOF Writer
   │
   ▼
AOF file
   │
   ▼
RESP response
   │
   ▼
Client
```

---

# Scope & Limitations

MyRedis intentionally implements a subset of Redis functionality.

It does **not** attempt to reproduce every Redis feature or match Redis's internal implementation.

The current scope focuses on:

- A subset of Redis commands.
- Single-node operation.
- Python-based in-memory storage.
- Approximate memory accounting.
- Basic Pub/Sub.
- AOF persistence and rewriting.

The purpose is to demonstrate the underlying engineering concepts rather than reproduce the entire Redis codebase.

---

# Learning Outcomes

By building MyRedis, I gained practical experience with:

- Designing a TCP server from scratch.
- Implementing a wire protocol.
- Understanding how Redis clients communicate with a server.
- Writing asynchronous Python services.
- Managing concurrent clients.
- Designing layered storage architecture.
- Implementing TTL and expiration.
- Building an LRU eviction mechanism.
- Implementing append-only persistence.
- Designing Pub/Sub communication.
- Adding observability and metrics.
- Containerizing a backend service.
- Measuring system performance.

---

# Potential Future Improvements

Possible extensions include:

- Transactions and `MULTI` / `EXEC`.
- Optimistic locking with `WATCH`.
- Sorted sets.
- Hashes.
- Streams.
- More Redis-compatible commands.
- More sophisticated memory accounting.
- Additional eviction policies such as LFU.
- Authentication and authorization.
- TLS support.
- Replication.
- Master/replica architecture.
- Snapshot persistence.
- Cluster/sharding support.
- More advanced observability.
- Distributed benchmarking.

---
