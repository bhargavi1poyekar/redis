# MyRedis – Redis-Compatible In-Memory Database Server

[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)
[![AsyncIO](https://img.shields.io/badge/asyncio-✔-green.svg)](https://docs.python.org/3/library/asyncio.html)
[![Tests](https://img.shields.io/badge/tests-23%20passing-brightgreen)](https://github.com/yourusername/my-redis)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

**A production‑ready, Redis‑compatible in‑memory database server built from scratch using Python and AsyncIO.**

This project demonstrates deep understanding of network programming, asynchronous I/O, protocol design, and system architecture. It is designed to be **resume‑worthy** – a tangible showcase of backend systems engineering skills.

---

## Why This Project?

In today’s cloud‑native world, understanding **how databases work under the hood** separates strong backend engineers from the rest. This implementation covers:

- **TCP networking** – handling concurrent clients with non‑blocking I/O.
- **RESP protocol** – the wire protocol used by Redis, with full parsing/encoding.
- **Async programming** – leveraging Python’s `asyncio` for high concurrency.
- **Data structures** – in‑memory storage with TTL, eviction, and more.
- **Persistence** – Append‑Only File (AOF) for crash recovery.
- **Pub/Sub** – real‑time message broadcasting.
- **Docker** – containerised deployment.
- **Benchmarking** – performance tuning with metrics.

By building this, I’ve gained hands‑on experience that directly translates to building scalable microservices, caching layers, and distributed systems.

---

## Features (Current & Planned)

### Completed
- **Asynchronous TCP server** using `asyncio.start_server`.
- **Full RESP parser & encoder** – handles all data types (Simple Strings, Errors, Integers, Bulk Strings, Arrays) and correctly handles **streaming/partial packets**.
- **Concurrent client handling** – event‑loop based, no blocking.
- **Comprehensive test suite** – unit and integration tests using `pytest‑asyncio` (23 passing tests).
- **Production‑grade code** – type hints, docstrings, logging, OOP design.

### In Progress
- **Core commands**: `SET`, `GET`, `DEL`, `EXISTS`, `INCR`, `DECR`, `MSET`, `MGET`.
- **TTL & Expiration**: `EXPIRE`, `TTL`, automatic key cleanup.

### Roadmap
- **Data structures**: Lists and Sets (selected commands).
- **Persistence**: Append‑Only File (AOF) with replay on restart.
- **Pub/Sub**: `SUBSCRIBE`, `PUBLISH` with concurrent subscribers.
- **Eviction**: LRU cache eviction on memory limit.
- **Monitoring**: `INFO` command, metrics endpoint.
- **Docker**: Dockerfile + docker‑compose.
- **Benchmarking**: Performance tests (requests/sec, latency percentiles).

---

##  Technology Stack

| Component          | Technology                               |
|--------------------|------------------------------------------|
| Language           | Python 3.9+                              |
| I/O Framework      | AsyncIO (native)                         |
| Networking         | TCP sockets (`asyncio.StreamReader/Writer`) |
| Protocol           | RESP (REdis Serialization Protocol)      |
| Testing            | pytest, pytest‑asyncio                   |
| Containerisation   | Docker / docker‑compose (planned)        |
| Monitoring         | Prometheus / custom metrics (planned)    |

---

## Project Structure

redis/

├── src/  
│   ├── __init__.py  
│   ├── main.py              # Entry point  
│   ├── server.py            # RedisServer class (TCP acceptor)  
│   └── protocol.py          # RESPProtocol (parser/encoder)  
│  
├── tests/  
│   ├── __init__.py  
│   ├── conftest.py          # Fixtures (server, client)  
│   ├── test_protocol.py     # Unit tests for RESP  
│   └── test_server.py       # Integration tests  
│  
├── requirements.txt  
├── Dockerfile               # Planned  
├── docker-compose.yml       # Planned  
└── README.md


---

## Getting Started

### Prerequisites
- Python 3.9 or higher
- `pip` (or `venv`)

### Installation

```bash
# Clone the repository
git clone https://github.com/yourusername/my-redis.git
cd my-redis

# Create a virtual environment (optional but recommended)
python -m venv venv
source venv/bin/activate   # On Windows: venv\Scripts\activate

# Install dependencies
pip install -r requirements.txt

python -m src.main

```

### Connecting with redis‑cli

```bash

redis-cli -p 6380
127.0.0.1:6380> PING
OK  # (currently replies +OK to any command)

```