# Benchmarking My Redis Clone Honestly: the Benchmark That Measured the Wrong Thing, and a Look Back

![Cover: "Benchmarking my Redis clone honestly: the benchmark that measured the wrong thing, and a look back", with the subtitle "INFO that always said 0, a Docker image nobody could reach, a benchmark that ran out of ports, and what 10 parts taught me". A card on the right shows an alternating old-versus-new benchmark of SET, 3 runs each, median: with an empty server and 1 client, 1,921 requests per second old and 1,695 new, the same within noise; with 10 clients, 1,704 old and 4,413 new; with 100,000 keys stored and 1 client, 22 old and 1,871 new](images/part10-cover.png)

### Part 10 of "Building MyRedis": INFO that always said 0, a Docker image nobody could reach, a benchmark that ran out of ports, and what 10 parts taught me

---

On the last day of building MyRedis, in September, I added the things that make a project *look* finished: an `INFO` command for monitoring, a Docker image, and a benchmark script. Then I ran the benchmark, saved the results, and wrote a README.

They're the parts I checked least. They came last, I was tired, and they all "worked": the benchmark printed numbers, Docker had a file, `INFO` printed a page of stats.

So for this final part, I re-read them the way I re-read everything else in this series. **All three were wrong in a way that looked fine.** `INFO` reported zero memory, always. The Docker image would have started a server that nothing outside the container could reach. And the benchmark was mostly measuring how fast Windows opens TCP connections, until it ran out of them.

Then I'll run the benchmark properly, and look back at the whole series.

---

## INFO: a page of stats, one of them always 0 📊

`INFO` is how you ask Redis "how are you doing?". MyRedis answers in the same style: one `name:value` per line, in sections. Here's what it said after I set three keys:

```
# Memory
used_memory:0
used_memory_human:0B
# Stats
total_commands_processed:7
cache_hits:1
cache_misses:1
cache_hit_ratio:50.0%
# Keyspace
db0:keys=3,expires=1,avg_ttl=59
```

**`used_memory:0`, with three keys stored.** I checked the September code: same answer. It has said 0 since the day `INFO` was added.

The bug is a value computed and then thrown away:

```python
info = self.metrics.get_info()
info["used_memory"] = self.storage.eviction_policy.get_current_memory()   # 1. put it here
...
return self.metrics.get_info_string()     # 2. which builds a NEW dict from scratch
```

Line 1 writes the memory figure into a dictionary. Line 2 ignores that dictionary, calls `get_info()` again, and gets a fresh one with `used_memory: 0`. The keyspace line worked only because those values *also* happened to be copied onto the metrics object.

Now the memory figure is stored on the metrics object too, and `INFO` says `used_memory:422` for the same three keys. That's exactly the sum of their estimated sizes (78 + 73 + 271). A new test checks it.

(This only became meaningful in Part 9, by the way. Before that, the running memory count was wrong anyway.)

> **Lesson:** a number that's always the same is a number nobody is checking. If a stat never moves, test that it *can*.

## Docker: a healthy container nobody could reach 🐳

I don't have Docker on this laptop, so I couldn't build or run the image. This section is from **reading** the files, and I've said exactly that in the honest section below. But three things stood out.

**1. The server listens on 127.0.0.1.** `main.py` starts the server on `127.0.0.1`, which means "only accept connections from this same machine". Inside a container, "this same machine" is **the container itself**. `docker run -p 6380:6380` forwards your port into the container, but the server isn't listening on the address that traffic arrives at. So the README's `docker run` command would start a server nobody outside could connect to.

And the health check would have made it worse. It connects to `localhost` **from inside** the container, where the server *is* listening, so Docker would have reported the container as **healthy**.

The fix is one setting. `main.py` now reads the address from an environment variable, `MYREDIS_HOST`, and the Dockerfile sets it to `0.0.0.0` (all addresses). Outside Docker, the default is still `127.0.0.1`. I checked both on my laptop, without Docker:

```
MYREDIS_HOST unset:     listening on 127.0.0.1:6380
MYREDIS_HOST=0.0.0.0:   listening on 0.0.0.0:6380
```

**2. The ignore file was never used.** Docker looks for a file called `.dockerignore`, with a dot, to decide which files to leave out of the image. Mine was called `dockerignore`, **without the dot**. So it was ignored, and `COPY . .` would have copied everything: my `venv/`, the `.git` folder, the `tests/`, and my 1.1 MB `aof.log` full of test data. Renamed.

**3. A capital letter.** `docker-compose.yml` asked for `Dockerfile`, but the file is called `dockerfile`. On Linux, where file names are case-sensitive, that's a different file. Fixed to match.

> **Lesson:** a health check that runs from inside the thing it's checking can only tell you it's alive, not that anyone can reach it.

---

## The benchmark that measured the wrong thing 🏎️

My September benchmark results are still in the repo: 16 saved runs. Most say MyRedis handled **between 337 and 776 requests per second**.

Here's the heart of the benchmark client:

```python
async def send_command(self, command):
    start = time.perf_counter()
    reader, writer = await asyncio.open_connection(self.host, self.port)   # connect
    writer.write(self.protocol.encode_command(command))
    response = await self.protocol.parse_value(reader)
    writer.close()                                                           # hang up
    await writer.wait_closed()
    return time.perf_counter() - start, response
```

**Every request opened a brand-new TCP connection, and closed it.** That's not how anyone uses Redis. A real client connects once and sends thousands of commands down the same connection. Connecting is the expensive part: a back-and-forth with the operating system before a single byte of the command is sent.

It's like timing how fast a shop serves customers, but making each one walk out and queue at the door again between items.

So I ran it both ways, on the same (old) server code, in the same session, 3 runs each:

```
                  new connection per request    one connection per client
1 client               744 req/s                    2,284 req/s
10 clients             448 req/s                    1,011 req/s
```

The connecting alone cut throughput to between a third and a half.

### Then it ran out of ports 🚪

At 50 clients, the old benchmark started failing. **402 requests** got this error from Windows:

```
OSError: [WinError 52] You were not connected because a duplicate name exists on the network.
```

That's a confusing message, so I counted connections instead. When a TCP connection closes, the operating system keeps its port **reserved for a while** (a state called `TIME_WAIT`), in case late packets arrive. Each connection from my benchmark used a fresh port. I checked right after:

```
connections in TIME_WAIT to the test port:   16,233
ports Windows hands out for connections:     16,384
```

**The benchmark had used up almost every port on the machine.** And here's the worst part: the script caught each failure, printed it, and then **carried on and reported a throughput**, calculated from the requests that happened to succeed. If you only looked at the summary, it looked like a slow server, not a broken test.

The fix: each benchmark client opens **one connection** and reuses it, and failed requests are now **counted and shown** in the results, instead of quietly left out.

> **Lesson:** before you trust a benchmark, ask what it's really timing. Mine was timing the operating system.

### My laptop isn't a lab 🧪

Then I hit a different problem. I ran the *same* one-connection test on the *same* code an hour later, and got **625 requests per second**, not 2,284. Nothing had changed except the time of day, and whatever else my laptop was doing.

That means you **can't compare a "before" from one moment with an "after" from another**. So for the final comparison, I put the old code (before Parts 9 and 10) and the new code side by side. Then I ran them **alternately**: old, new, old, new, old, new. Same laptop, same minutes, `SET` commands, 3 runs each:

```
                                old           new
empty server, 1 client       1,921 req/s   1,695 req/s    (same, within noise)
empty server, 10 clients     1,704 req/s   4,413 req/s    (2.6×)
100,000 keys, 1 client          22 req/s   1,871 req/s    (85×)
```

The first row shows the fixes don't make one lonely client faster. The individual runs ranged from 1,187 to 2,933, which is wider than the gap between old and new. The last row is Part 9's eviction fix: with 100,000 keys stored, the old code re-counted every key on every write and managed **22 writes a second**.

![Benchmarking MyRedis, before and after. Left: the old benchmark opened a new TCP connection for every request. On the same old server code, 3 runs each: 1 client, 744 requests per second with a new connection per request versus 2,284 with one connection per client; 10 clients, 448 versus 1,011. At 50 clients, 402 requests failed, and Windows had 16,233 connections to the test port in TIME_WAIT, out of 16,384 ports. Right: old code versus new code, run alternately, SET, 3 runs each, median: empty server with 1 client, 1,921 versus 1,695, the same within noise; 10 clients, 1,704 versus 4,413; 100,000 keys stored with 1 client, 22 versus 1,871](images/part10-benchmark.png)

### The benchmark, run properly 📈

With the fixed benchmark against a server set up like `main.py` (AOF on, 100 MB eviction limit), 200 requests per client, median of 3 runs:

```
           1 client       10 clients      50 clients
SET        942 req/s      1,337 req/s     1,523 req/s
GET      1,307 req/s      2,738 req/s     2,831 req/s
PING     1,321 req/s      2,927 req/s     3,001 req/s
           0 failed requests in all 27 runs
```

So the honest summary: on my laptop, MyRedis handles **roughly 1,000 to 3,000 requests a second**, depending on the command and how many clients are talking at once. `SET` is the slowest. It's also the only one of the three that writes to memory and queues a line for the AOF, which is my best guess at why, though I haven't measured it.

I haven't run real Redis on this laptop, so I can't give you a fair comparison. I'd rather leave that line empty than make one up.

---

## Three small things from the final day 🧹

**A `print` for every array item.** Deep in the response encoder sat a debug line I'd forgotten:

```python
print(f"[DEBUG] Encoding item: {item} (type: {type(item).__name__})")
```

It ran for **every item** of every array MyRedis sent back. Timing just the encoder on a 100-item reply (median of 5 runs, with the output going to a file):

```
with the print:     348 µs
without:             84 µs
```

That's **4× slower** for any command that returns a list. I also tried to see it end to end, with `LRANGE` over the network, and couldn't: the run-to-run noise (107 to 427 requests a second) was bigger than the effect. Measuring the encoder alone is what showed it. A test now checks that encoding prints nothing.

**Shutdown never shut down.** `main.py` ended with `server.close()`, but `close()` is an `async` function, and it wasn't awaited. Calling an `async` function without `await` doesn't run it. It just creates a coroutine object, and Python said so on every shutdown:

```
RuntimeWarning: coroutine 'RedisServer.close' was never awaited
```

So the steps inside it (cancelling the cleanup loop, closing the listening socket) never ran. Now it's `await server.close()`, and a test checks that `close()` really runs when the server shuts down.

**The README.** It said "**production-ready**" on line 9 and "**not a replacement for production Redis**" a few lines later. It also claimed "80+ tests" and linked to `yourusername`. It told you to run `benchmark_suite.py` (the file is `benchmark_suit.py`). And it showed example benchmark numbers that don't match any of my 16 saved results. All fixed. The example is now a real run, with a note that a second run a few minutes later was less than half as fast.

---

## Being honest 🙋

- **I haven't built or run the Docker image.** Docker isn't installed on this laptop. The three Docker fixes come from reading the files; only the `MYREDIS_HOST` setting was tested, without Docker.
- **Benchmark numbers are noisy.** The same test varied by up to 2× between runs. That's why the old-versus-new comparison alternates them. Three runs each is still a small sample.
- **No comparison with real Redis.** Not in this part, and not in the series.
- **`INFO` says `redis_version:7.0.15 (MyRedis)`.** I left it, but it borrows a real Redis version number. I haven't checked whether any client library changes its behaviour because of it.
- **Listening on `0.0.0.0` in Docker means anyone who can reach that port can use MyRedis.** There's no password. Don't publish the port anywhere public.

---

## Looking back at ten parts 🔭

I started this series to re-learn my own project by explaining it. I expected to find a few rough edges. Instead, I found that **almost every part had a real bug**, and most of them looked like working code.

![Ten parts, measured. For each part, what was fixed and what's still open. Part 1, the TCP server: 3 clients served in 3.01 seconds async versus 9.01 blocking. Part 2, RESP: fixed, the server lost its place after bad input and ran the wrong command; open, no limit on declared lengths. Part 3, commands: fixed, wrong argument counts and INCR accepting values like 1_000. Part 4, expiry: fixed, four expiry edge cases; open, the cleanup loop scans every key. Part 5, lists and sets: fixed, a queue that slowed down as it grew, 12.6 seconds to 0.12 seconds. Part 6, the AOF: fixed, a failed write erased later writes, and expired keys came back; open, fsync blocks about 2.9 ms per write. Part 7, AOF rewrite: fixed, an expired key saved forever; open, a 4-second freeze with 1 million keys. Part 8, Pub/Sub: fixed, the server stopped listening to subscribers; open, a stuck subscriber's queue grows without limit. Part 9, eviction: fixed, a recount of every key on every write, 237 ms to 3.7 microseconds, and evictions undone by a restart; open, memory estimate 1.1 to 2.3 times too low. Part 10: fixed, INFO memory, shutdown, Docker settings, the benchmark. In total, 9 fix commits, and tests went from 81 to 120](images/part10-lookback.png)

**9 fix commits**, and the test suite went from **81 to 120**. Each fix came with tests that fail on the code before it.

If I had to keep just five lessons from the whole series, they'd be these:

1. **In an async server, one line that doesn't `await` blocks everyone** (Parts 1, 4, 6 and 7). It came back four times in four disguises: a blocking write, a full scan, an `fsync`, a rewrite.
2. **A log should record what happened, written so it means the same thing whenever it's read** (Parts 6, 7 and 9). Failed writes, relative expiry times and unrecorded evictions all broke restarts in different ways.
3. **"In memory" isn't the same as "true"** (Parts 4 and 7). Lazy expiry means a key can sit there dead. Anything that reads memory directly has to check.
4. **Keep a number right as you go, instead of recounting it** (Parts 5 and 9). And test that it matches the slow way.
5. **Before you trust a measurement, ask what it's really measuring** (Parts 9 and 10). A memory limit that undercounts, a stat that's always 0, a benchmark timing the operating system.

And the meta-lesson, the reason this series exists: **re-reading your own code with fresh eyes, and measuring instead of assuming, finds things that writing it never will.** Every bug in this series passed the tests I had at the time. Most of them I'd have sworn weren't there.

## What's still on the list 📝

These are measured and written up, but not fixed:

- the **cleanup loop** still scans every key with an expiry, about 33 ms every 5 seconds with a million of them (Part 4)
- **`fsync` mode** blocks the event loop, about 2.9 ms per write (Part 6)
- an **AOF rewrite** of a million keys freezes the server for about 4 seconds (Part 7)
- a **subscriber that stops reading** makes the server hold every message (Part 8)
- the **memory estimate** is 1.1–2.3× too low (Part 9)
- **no comparison with real Redis**, anywhere

If you've got ideas for any of them, the comments are open. The RTFM series got better because readers pointed things out, and I'd love the same here.

## Where we are 🗺️

- ✅ fixed: `INFO` reports memory (it said 0 since September)
- ✅ fixed: the Docker setup (listening address, ignore file, file name), from reading only
- ✅ fixed: the benchmark uses one connection per client and counts failures
- ✅ fixed: a debug `print` that made encoding a 100-item reply 4× slower
- ✅ fixed: shutdown actually runs `server.close()`
- ✅ fixed: the README says what's true
- ✅ measured, honestly: about 1,000–3,000 requests a second on my laptop
- ✅ 120 tests passing

That's the end of "Building MyRedis". Thank you for reading all ten parts, or even just this one. 🙏

---

*🧭 Building MyRedis, the series:*
1. [I Built My Own Redis to See What Happens When You Type SET](https://medium.com/@bpoyeka1/i-built-my-own-redis-to-see-what-happens-when-you-type-set-d0a846e735b7)
2. [Teaching My Redis Clone to Read RESP, the Language Every Redis Client Speaks](https://medium.com/@bpoyeka1/teaching-my-redis-clone-to-read-resp-the-language-every-redis-client-speaks-1d9851d1ae79)
3. [From if/elif to a Command Registry: How My Redis Clone Runs SET, GET and INCR](https://medium.com/@bpoyeka1/from-if-elif-to-a-command-registry-how-my-redis-clone-runs-set-get-and-incr-377e9ab7395a)
4. [How My Redis Clone Forgets: Expiring Keys Lazily and in the Background](https://medium.com/@bpoyeka1/how-my-redis-clone-forgets-expiring-keys-lazily-and-in-the-background-d6c0cc76a461)
5. [Adding Lists and Sets to My Redis Clone, and the Queue That Slowed Down as It Grew](https://medium.com/@bpoyeka1/adding-lists-and-sets-to-my-redis-clone-and-the-queue-that-slowed-down-as-it-grew-a993aa843ec3)
6. [Surviving a Restart: How My Redis Clone Saves Every Write to an Append-Only File](https://medium.com/@bpoyeka1/surviving-a-restart-how-my-redis-clone-saves-every-write-to-an-append-only-file-34a62dd38a63)
7. [Rewriting the Append-Only File: How My Redis Clone Turned 6 MB of History into 42 Bytes](https://medium.com/@bpoyeka1/rewriting-the-append-only-file-how-my-redis-clone-turned-6-mb-of-history-into-42-bytes-a6fe36608194)
8. [Pub/Sub in My Redis Clone: the Bug That Wasn't in the Server, and the Two That Were](https://medium.com/@bpoyeka1/pub-sub-in-my-redis-clone-the-bug-that-wasnt-in-the-server-and-the-two-that-were-357e97615926)
9. [When Memory Runs Out: How My Redis Clone Picks Which Keys to Forget](https://medium.com/@bpoyeka1/when-memory-runs-out-how-my-redis-clone-picks-which-keys-to-forget-4f8d7b4ae93d)
10. **Benchmarking My Redis Clone Honestly: the Benchmark That Measured the Wrong Thing, and a Look Back** ← you are here
