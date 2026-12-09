# Series guide: "Building MyRedis" (Medium blog series)

A brief for anyone (including Claude) helping write this series. Read this before drafting a part.

## Who's writing, and why

- The author built MyRedis, a Redis-compatible server in Python (asyncio), in about a week. The phases are in the git history from 2026-09-01 to 2026-09-08.
- The series is a **learning process**. The author is re-learning each piece while explaining it. If a part shows the code can be improved, we improve it, and the post says so.
- It follows an earlier series by the same author, "Building RTFM" (a RAG assistant over the AWS boto3 docs, 8 parts so far). Readers of that series improved the project in the comments, and Part 8 was about that. Keep the same honest, show-your-work tone.

## Voice and format (copied from the RTFM series)

- **First person, friendly, plain English.** Write for a reader who knows some Python but has never built a server. Explain every term the first time it appears, with an everyday analogy (RTFM used "a librarian and a writer"; this series uses "a waiter in a restaurant" for the event loop).
- **Short paragraphs.** Bold the key phrase in a paragraph. A little humour is fine.
- **Emoji in section headings** (one each, e.g. `## The experiment 🧪`). This is the series style. Don't put emoji in body text much.
- **Explain the why, not a code dump.** Short code snippets only (roughly 5–15 lines), always followed by what they mean.
- **Every number is measured.** Run the experiment, report the real output, and say how many runs or clients it covers. Never write a number or a claim about Redis internals that wasn't checked. If unsure, leave it out or say "I haven't measured this yet".
- **Small samples get counts, not just percentages** (a lesson from an RTFM reader).
- **Lessons as blockquotes:** `> **Lesson:** ...`
- **A "Being honest" section** near the end: limits of what was shown, and what's still wrong.
- **A "Where we are" checklist** with ✅ items.
- End with a teaser for the next part, `See you in Part N!`, then a series footer listing all published parts with `← you are here` on the current one. Unpublished parts appear as `*Coming soon: ...*`.

### Post skeleton

```
# <Catchy title>
![Cover alt text that describes the image fully](images/partN-cover.png)
### Part N of "Building MyRedis": <one-line subtitle>
---
<hook: a relatable moment, 3-6 short paragraphs>
---
## <sections with emoji>
> **Lesson:** ...
## Being honest 🙋
## Where we are 🗺️
<teaser>
See you in Part N+1!
---
*🧭 Building MyRedis, the series:*
1. ... ← you are here
```

## Images

- **No markdown tables in posts.** Medium doesn't render them, so every table becomes an image.
- Stored in `docs/blog/images/` as `partN-<name>.png`.
- Made as small HTML pages rendered to PNG with headless Edge at 2x scale (`--screenshot --force-device-scale-factor=2`). Cover: 1400x700, dark plum background, coral `#ff6b5b` badge "BUILDING MYREDIS · PART N", big title, subtitle, 4 tag pills, and a card on the right showing the part's key result. Charts and tables: white background, 1000px wide.
- Don't use the official Redis logo or branding. Our own design only.
- Alt text should describe what the image shows, including the numbers.

## Medium tags

- Give 5 tags in chat when a part is ready, not inside the post. Part 1 suggestion: Redis, Python, Asyncio, Backend Development, Learning In Public.

## Git

- Posts live in this repo under `docs/blog/`. Commit on a branch, not main.
- **No `Co-Authored-By: Claude` or any AI attribution in commits or PRs.**
- Ask before pushing.

## Series plan (one part per phase, roughly)

| Part | Topic | Code | Story / experiment |
|---|---|---|---|
| 1 | Why build Redis; a TCP server; async vs blocking | Phase 1 (`43d4b06`), `src/server.py` | 3 clients, 3 s each: 9.01 s blocking vs 3.01 s async (measured) |
| 2 | RESP: how Redis clients and servers talk | `src/protocol.py`, `tests/test_protocol.py` | Strings vs bytes bug (issues.md Issue 1); partial TCP reads |
| 3 | Commands: from if/elif to a registry | `src/commands/` | issues.md Issue 4; `INCR` on non-numbers; `WRONGTYPE` |
| 4 | TTL and expiry: lazy + background cleanup | `src/storage/data_store.py`, `server.py` cleanup loop | Show a key expiring both ways |
| 5 | Lists, sets, and the storage facade | `src/storage/*` | Why separate stores |
| 6 | AOF persistence: surviving a restart | `src/persistence.py` | Blocking writes (Issue 9); `task_done` hang (Issue 10); kill and replay demo |
| 7 | AOF rewrite: a log that doesn't grow forever | `persistence.py` rewrite + `auto_rewrite_monitor` | Measure file size before/after (`aof.log` is ~1.1 MB now) |
| 8 | Pub/Sub, and the bug that wasn't in the server | `src/pubsub.py`, `src/client.py` | issues.md: the client closed the connection after SUBSCRIBE |
| 9 | LRU eviction and memory limits | `src/eviction.py` | Fill past max memory, show which keys go |
| 10 | INFO, Docker, benchmarks, and an honest review | `metrics.py`, `dockerfile`, `benchmark.py` | Re-run the benchmark; fix findings below and measure again |

## Things noticed in the code (check each before writing about it)

These are good material for "re-reading my own code" moments. None of them is fixed yet.

1. `src/main.py:84`: `server.close()` is an `async def` but isn't awaited, so the shutdown steps inside it never run. Also `monitor_task` is unbound in `finally` if `aof.replay` raises.
2. `src/protocol.py:191`: a debug `print` runs for **every item of every array** the server encodes. It probably slows the benchmark (unmeasured; measure before and after removing it in Part 10).
3. `src/server.py:40,43`: `Storage()` is created twice; the first one is thrown away. `server.py:133,138` also has leftover `print`s in the subscriber loop.
4. `src/server.py:221`: write commands are logged to the AOF **before** they run, so a write that fails (e.g. `INCR` on a non-number) is still logged and replayed. Verify in Part 6.
5. `EXPIRE` is logged with relative seconds. On replay the countdown restarts from the replay time, so keys may live longer after a restart. Verify in Part 4 or 6.
6. README: says "production-ready" near the top but "not a replacement for production Redis" just below; badge and clone links still say `yourusername`; mentions `benchmark_suite.py` but the file is `benchmark_suit.py`; says "80+ tests" (81 pass as of 2026-12-08).

## Facts already checked

- `pytest tests` → **81 passed** (2026-12-08).
- Server listens on `127.0.0.1:6380` (real Redis's default is 6379, so both can run side by side).
- Phase 1 experiment script: kept outside the repo; it starts the Phase 1 server twice (once with `await asyncio.sleep(3)`, once with `time.sleep(3)`) and times 3 clients connecting together.
