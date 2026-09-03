# MyRedis – Redis-Compatible In-Memory Database Server

[![Python 3.9+](https://img.shields.io/badge/python-3.9+-blue.svg)](https://www.python.org/downloads/)
[![AsyncIO](https://img.shields.io/badge/asyncio-✔-green.svg)](https://docs.python.org/3/library/asyncio.html)
[![Tests](https://img.shields.io/badge/tests-80%2B%20passing-brightgreen)](https://github.com/yourusername/my-redis)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

**A production‑ready, Redis‑compatible in‑memory database server built from scratch using Python and AsyncIO.**

This project demonstrates deep understanding of network programming, asynchronous I/O, protocol design, system architecture, and data structure implementation. It is designed to be **resume‑worthy** – a tangible showcase of backend systems engineering skills.

---

## Why This Project?

In today’s cloud‑native world, understanding **how databases work under the hood** separates strong backend engineers from the rest. This implementation covers:

- **TCP networking** – handling concurrent clients with non‑blocking I/O.
- **RESP protocol** – the wire protocol used by Redis, with full streaming parser/encoder.
- **Async programming** – leveraging Python’s `asyncio` for high concurrency.
- **In‑memory storage** – with TTL, expiration, lazy cleanup, and background eviction.
- **Multiple data structures** – strings, lists, and sets with full command support.
- **Command routing** – using a registry pattern for extensibility.
- **Persistence** – Append‑Only File (AOF) support (Phase 6, planned).
- **Pub/Sub** – real‑time message broadcasting (Phase 7, planned).
- **Docker** – containerised deployment (Phase 10, planned).
- **Benchmarking** – performance tuning with metrics (Phase 11, planned).

By building this, I’ve gained hands‑on experience that directly translates to building scalable microservices, caching layers, and distributed systems.

---

## Features (Current & Planned)

### ✅ Completed
- **Asynchronous TCP server** using `asyncio.start_server`.
- **Full RESP parser & encoder** – handles all data types (Simple Strings, Errors, Integers, Bulk Strings, Arrays) with robust streaming/partial packet handling.
- **Concurrent client handling** – event‑loop based, no blocking, with backpressure via `drain()`.
- **Comprehensive test suite** – **80+ passing tests** (unit + integration) using `pytest‑asyncio`.
- **Production‑grade code** – type hints, docstrings, logging, OOP design, and clean architecture.
- **Core commands**:
  - **Strings**: `SET`, `GET`, `DEL`, `EXISTS`, `INCR`, `DECR`, `MSET`, `MGET`, `PING`.
  - **TTL**: `EXPIRE`, `TTL`, lazy expiration, background cleanup (every 5 seconds).
- **Data structures**:
  - **Lists**: `LPUSH`, `RPUSH`, `LPOP`, `RPOP`, `LRANGE`.
  - **Sets**: `SADD`, `SREM`, `SMEMBERS`, `SISMEMBER`.
- **Refactored architecture** – type‑specific stores (StringStore, ListStore, SetStore) and command groups for maintainability.

### In Progress
- **Persistence** – Append‑Only File (AOF) with crash recovery (Phase 6).

### Roadmap
- **Phase 6**: Persistence (AOF).
- **Phase 7**: Pub/Sub (`SUBSCRIBE`, `PUBLISH`).
- **Phase 8**: LRU eviction on memory limit.
- **Phase 9**: Monitoring (`INFO`, metrics endpoint).
- **Phase 10**: Dockerisation.
- **Phase 11**: Benchmarking and performance optimisation.

---

## 🛠️ Technology Stack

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
│   ├── main.py                 # Entry point
│   ├── server.py               # RedisServer (TCP acceptor)
│   ├── protocol.py             # RESPProtocol (parser/encoder)
│   │
│   ├── storage/
│   │   ├── __init__.py
│   │   ├── data_store.py       # Low-level dict + TTL
│   │   ├── string_store.py     # String operations
│   │   ├── list_store.py       # List operations
│   │   ├── set_store.py        # Set operations
│   │   └── storage.py          # Facade combining all stores
│   │
│   └── commands/
│       ├── __init__.py
│       ├── handler.py          # Command registry + router
│       ├── string_commands.py  # Handlers for string commands
│       ├── list_commands.py    # Handlers for list commands
│       └── set_commands.py     # Handlers for set commands
│
├── tests/
│   ├── __init__.py
│   ├── conftest.py             # Fixtures (server, client, storage)
│   ├── test_protocol.py        # RESP unit tests
│   ├── test_server.py          # Integration tests (TCP)
│   ├── test_storage.py         # Storage unit tests
│   ├── test_commands.py        # Command handler unit tests
│   ├── test_ttl.py             # TTL/expiration tests
│   ├── test_lists.py           # List command tests
│   └── test_sets.py            # Set command tests
│
├── requirements.txt
├── Dockerfile                  # Planned
├── docker-compose.yml          # Planned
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

## Architecture Deep-Dive

### 1. RESP Protocol Layer (`protocol.py`)

- **`RESPProtocol`** class handles all encoding and decoding.
- **Streaming support**: Uses `reader.readexactly()` and `reader.readline()`, which suspend coroutines until the required bytes arrive—making them suitable for handling partial TCP packets.
- **Recursive array parsing**: Supports nested RESP arrays.
- **Separation of responsibilities**:
  - `encode_command()` for client commands using bulk strings.
  - `encode_response()` for server replies.

---

### 2. Storage Layer (`storage/`)

- **`DataStore`** – Low-level dictionary storage with TTL timestamps and expiration logic.
- **`StringStore`**, **`ListStore`**, and **`SetStore`** – Type-specific operations. Each raises a `TypeError` when an operation is attempted on the wrong data type.
- **`Storage`** – A facade that combines all stores and exposes a unified public API.

---

### 3. Command Layer (`commands/`)

- **Registry pattern** – Commands are mapped to handlers through a dictionary, making the command system extensible.
- **`StringCommands`**, **`ListCommands`**, and **`SetCommands`** – Groups of command handlers organized by data type.
- **`CommandHandler`** – The central router that looks up commands and dispatches them to the appropriate handler.

---

### 4. Server Layer (`server.py`)

- **`RedisServer`** – Owns the TCP socket and spawns a coroutine for each connected client.
- Each client loop follows this flow:

  ```text
  Parse Command → Execute Command → Encode Response → Send Response