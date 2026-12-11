# Rewriting the Append-Only File: How My Redis Clone Turned 6 MB of History into 42 Bytes

![Cover: "Rewriting the append-only file: how my Redis clone turned 6 MB of history into 42 bytes", with the subtitle "A 10-second startup that dropped to 0.17 s, a 4-second freeze, and an expired code that came back for good". A card on the right shows 100,000 INCRs plus 50,000 jobs pushed and popped. Before the rewrite: 6.00 MB, 200,000 commands, 10.1 s to start. After: 42 bytes, 1 command, 0.17 s to start](images/part7-cover.png)

### Part 7 of "Building MyRedis": a 10-second startup that dropped to 0.17 s, a 4-second freeze, and an expired code that came back for good

---

In Part 6, MyRedis learned to survive a restart by keeping a diary: every write goes to the end of an **append-only file** (AOF), and on startup it reads the diary back from the top.

The trouble with a diary is that it **only ever gets longer**. Increment a counter 100,000 times and the AOF holds 100,000 `INCR`s, even though the counter's whole story could be told in one line: `SET page:views 100000`.

I measured what that costs. A server with **one counter and an empty list** took **10 seconds to start**, because it had to replay 200,000 commands to get there.

In this part, MyRedis learns to **rewrite** its diary down to the shortest version. That one change cut startup to **0.17 s**. Then I found that the rewrite could **bring an expired key back to life, forever**. And I found it freezes the whole server while it runs, which wasn't what I promised at the end of Part 6.

---

## The problem: a diary that remembers everything 📚

Here's the experiment. I started MyRedis with an empty AOF and sent it, one at a time:

- `INCR page:views`, **100,000 times**
- `RPUSH jobs job-0` … `job-49999`: **50,000 jobs** onto a queue
- `LPOP jobs`, **50,000 times**, emptying it again

At the end, the whole dataset is **one key** (`page:views` = `100000`) and an empty list. But the AOF had written down every step:

```
AOF size:  6,288,890 bytes (6.00 MB)
Commands:  200,000
```

Then I started a server from that file, 5 times, and timed how long until it was ready to accept clients:

```
startup times: 10.21, 10.12, 10.52, 10.04, 10.02 s   (median 10.12 s)
```

**Ten seconds** of replaying history to rebuild one number. And it only gets worse: the file grows with every write, forever.

> **Lesson:** a log records **how you got here**. To restart, you only need **where you are**.

## The idea: write down the answer, not the working 🧮

Think of your bank. They don't hand you every transaction since you opened the account and ask you to add it up. The statement starts with an **opening balance**: one number that sums up everything before it.

An **AOF rewrite** does that for MyRedis. It ignores the old file completely and looks at **what's in memory right now**. Then it writes the **shortest list of commands** that would rebuild it:

```python
for key, (value, expiry) in storage.get_all_entries().items():
    if isinstance(value, bytes):           # a string
        commands.append([b"SET", key, value])
    elif isinstance(value, deque):         # a list, in order
        commands.append([b"RPUSH", key] + list(value))
    elif isinstance(value, set):           # a set
        commands.append([b"SADD", key] + list(value))
    if expiry is not None:                 # the exact time it dies (Part 6)
        commands.append([b"PEXPIREAT", key, to_ms(expiry)])
```

One command per key, plus one more if the key has an expiry. However many times a counter was incremented, it comes out as **one `SET`**. A list that was pushed and popped 50,000 times comes out as **one `RPUSH`** with whatever is left (or nothing at all, if it's empty).

![How an AOF rewrite works. On the left, the old aof.log: INCR page:views 100,000 times, RPUSH jobs 50,000 times, LPOP jobs 50,000 times: 200,000 commands, 6.00 MB. In the middle, memory right now: page:views = "100000", and jobs is empty. On the right, the new aof.log: one command, SET page:views 100000, 42 bytes. Below, the four steps: 1, wait for queued writes, then stop the writer; 2, build commands from memory; 3, write them to aof.log.tmp; 4, swap it in with os.replace, then restart the writer](images/part7-rewrite.png)

### Swapping the file safely 🔄

The new commands go into a **separate file** first, `aof.log.tmp`. Only when it's completely written does MyRedis swap it in:

```python
with open(temp_path, "wb") as f:
    for cmd in commands:
        f.write(self.protocol.encode_command(cmd))

os.replace(temp_path, self.filepath)   # the swap
```

`os.replace` **renames the new file over the old one** in a single step. If the server dies while writing the temp file, the old AOF is still there, whole. You never end up with half an old diary and half a new one.

There's one more detail. The background **writer task** from Part 6 holds the AOF open, appending to it. So the rewrite first waits for queued writes to reach the file, **stops the writer**, does the swap, and **starts the writer again** on the new file.

### What it did 📉

On the same experiment:

```
REWRITEAOF  →  OK (rewrote 1 commands)     in 7.5 ms
AOF after:     42 bytes
contents:      SET page:views 100000
```

**6.00 MB became 42 bytes.** And starting the server from it, 5 times:

```
startup times: 0.19, 0.16, 0.18, 0.17, 0.16 s   (median 0.17 s)
```

From **10.12 s to 0.17 s**. For comparison, starting with an **empty** AOF took 0.18 s (median of 5). So what's left is just Python and the server starting up; the replay itself is too small to see. `GET page:views` still said `100000` both times.

Then I tried it on something real: the `aof.log` sitting in my repo, left over from my testing in September. It was **1.1 MB, 25,313 commands**. After a rewrite: **103 commands, 4,778 bytes**.

> **Lesson:** you can always throw history away, as long as you keep the **current state**.

---

## Doing it automatically ⏰

Nobody wants to remember to type `REWRITEAOF`. So MyRedis has a small background task in `main.py` that checks the file every 30 seconds and rewrites it when **both** of these are true:

1. the file is **at least 10 MB**, and
2. it has **doubled** since the last rewrite

The second rule matters. If a rewrite leaves a 12 MB file (because there's genuinely 12 MB of data), the first rule alone would rewrite it again 30 seconds later, and again, forever. The doubling rule waits until there's **another 12 MB of history** before bothering.

To watch it work without writing 10 MB, I shrank the limit to 10 KB and checked every second:

```
after   250 INCRs:   5,250 bytes
after   500 INCRs:  10,500 bytes
after   750 INCRs:  15,750 bytes   → rewrite triggered
after 1,000 INCRs:   5,279 bytes   (1 SET + 250 new INCRs)
after 1,250 INCRs:  10,529 bytes   → rewrite triggered
after 1,500 INCRs:   5,280 bytes
```

The file grows, gets rewritten, and grows again: a **sawtooth** instead of a straight line up.

---

## Re-reading my own code: the code that came back for good 🧟‍♀️

Part 6 had a zombie: a one-time code that expired, then came back after a restart. I fixed that by saving expiry as an exact time. So for this part, I went looking for the zombie again, and found it in the rewrite.

Here's the old version of the expiry line:

```python
commands.append([b"SET", key, value])
...
if expiry is not None and expiry > now:     # only save future expiry times
    commands.append([b"PEXPIREAT", key, at_ms])
```

It looks sensible: why save an expiry time that's already passed? But remember Part 4. An expired key **isn't deleted the moment it expires**. It's deleted when someone reads it (lazy expiry) or when the cleanup loop runs, every 5 seconds. In Part 4, I measured a dead key sitting in memory for **up to 3.87 s** after it expired.

So picture a key that has expired but hasn't been cleaned up yet, when a rewrite runs:

1. The rewrite **saves the key** with `SET`, because it's still in memory.
2. It **skips the expiry**, because the expiry is in the past.

So the file now holds a **plain `SET` with no expiry at all**.

I tested it 5 times, each time with a fresh server:

```
SET otp 482913 EX 1
(wait 1.5 s: the code has expired, but cleanup hasn't run yet)
REWRITEAOF
AOF now:  SET otp 482913           ← no expiry
(hard kill, restart)
GET otp   →  "482913"
TTL otp   →  -1                    ← never expires
```

**5 of 5 times, the code came back.** And this zombie is worse than Part 6's. That one came back with 2 seconds to live. This one comes back with `TTL -1`, which means **no expiry, ever**. A one-time login code that works forever.

### The fix 🔧

Skip keys that have already expired, before writing anything for them:

```python
if expiry is not None and expiry <= now:
    continue    # dead, just not cleaned up yet: don't save it
```

With that, the same test gave an **empty AOF** and `GET otp → nil` after the restart, **0 of 5 times** back. I added a test that puts an already-expired key in memory, rewrites, replays, and checks it's gone. It fails on the old code and passes on the new. The suite is now **112 tests, all passing**.

> **Lesson:** with lazy expiry, **"in memory" doesn't mean "alive"**. Anything that reads memory directly, skipping the normal `GET` path, has to check the clock itself.

---

## The 4-second freeze 🥶

At the end of Part 6 I promised a rewrite "without stopping the server". Then I measured it, and **it stops the server**.

I loaded 1 million keys (with `MSET`, 1,000 keys at a time), and ran `REWRITEAOF` while a second client sent `PING` every millisecond and timed each reply. Three runs:

```
run 1:  rewrite took 3,977 ms   slowest PING 3,962 ms
run 2:  rewrite took 3,710 ms   slowest PING 3,695 ms
run 3:  rewrite took 3,877 ms   slowest PING 3,863 ms
```

Before each rewrite, the slowest `PING` was **1.4–1.7 ms**. During it, one `PING` waited **almost 4 seconds**: the whole length of the rewrite. Every client was frozen.

It's Part 1's trap one more time. Between taking the snapshot and swapping the file, the rewrite **never `await`s**. It builds a million commands, turns each one into RESP bytes and writes them out, all without giving the event loop a turn. (A profiler said about three-quarters of the time goes on the turning-into-bytes part.)

But I want to be fair to my past self, because the freeze is also why the rewrite is **correct**. Because nothing else can run in the middle, no command can change memory after the snapshot and get lost between the old file and the new one. The freeze and the safety come from the same line of code.

Fixing it properly means doing the rewrite **somewhere else** (another thread or process) on a frozen copy of the data, while the server keeps running. Any writes that happen during the rewrite are collected and added to the end of the new file. That's a real project, and I haven't done it. For now, the honest summary is: **a rewrite of 1 million keys freezes MyRedis for about 4 seconds**.

> **Lesson:** "no `await` in the middle" is both a guarantee and a cost. It makes the code safe and it makes everyone wait. Know which one you're paying for.

### And sometimes the file gets bigger 📈

One more surprise from that test. The file **before** the rewrite was **26.5 MB**: 1,000 `MSET` commands, each setting 1,000 keys. The file **after** was **38.9 MB**: 1,000,000 separate `SET`s.

The rewrite writes one command **per key**, and each one repeats its own `*3`, `$3`, `SET` header. When the original commands were already compact, the "compacted" file comes out bigger. The rewrite gives the **fewest-steps** version of history, not always the **smallest file**. Grouping string keys into `MSET`s would probably help (I haven't measured it), and it's on my list.

![AOF rewrite, measured. Counter and queue: 100,000 INCRs, plus 50,000 jobs pushed and popped; before 6.00 MB and 200,000 commands with a median startup of 10.12 s over 5 runs; after 42 bytes and 1 command, median startup 0.17 s. My real aof.log from September: before 1.1 MB, 25,313 commands; after 4,778 bytes, 103 commands. An expired one-time code still in memory during a rewrite: before, it came back after a restart in 5 of 5 runs with TTL -1, never expiring; after the fix, 0 of 5. 1 million keys loaded with MSET: the rewrite took 3.7 to 4.0 seconds over 3 runs, and the slowest PING waited 3.7 to 4.0 seconds, compared with 1.4 to 1.7 ms before; the file grew from 26.5 MB to 38.9 MB. Not fixed](images/part7-results.png)

---

## Being honest 🙋

- **A rewrite freezes the server.** About 4 s for 1 million keys (3 runs), and the automatic rewrite will do that at a moment nobody chose. Not fixed.
- **The rewritten file can be bigger** than the original, as with the 1 million `MSET` keys (26.5 MB → 38.9 MB). Not fixed.
- **I suspected a race and couldn't produce it.** I wondered whether a write that lands while the writer is stopping could be counted twice: once in the snapshot, once in the file. I ran 4 clients sending `INCR` while `REWRITEAOF` ran 20 times, in 5 runs (6,089 to 6,717 `INCR`s each). The count after a restart was **right every time, 0 of 5 wrong**. That's not proof it can't happen; it's just that I couldn't make it happen.
- **The swap isn't `fsync`ed.** The temp file is written and renamed, but never forced to disk first. A process crash is fine; a power cut in the wrong moment I haven't tested (same caveat as Part 6).
- **Small samples.** Startup times are 5 runs each, the freeze is 3 runs, the zombie test is 5 runs, all on one laptop. Nothing here is compared with real Redis.

## Where we are 🗺️

- ✅ `REWRITEAOF` rebuilds the AOF from memory: one command per key
- ✅ a 6.00 MB, 200,000-command AOF became 42 bytes; startup went from 10.12 s to 0.17 s (median of 5)
- ✅ my real 1.1 MB `aof.log` became 4,778 bytes
- ✅ automatic rewrites when the file is big enough **and** has doubled
- ✅ fixed: a rewrite can no longer bring back an expired key with no expiry (5 of 5 → 0 of 5)
- ✅ measured: a rewrite of 1 million keys freezes every client for about 4 s (not fixed)
- ✅ 112 tests passing

Next, something completely different. So far, every client has asked a question and got one answer. In **Part 8**, MyRedis learns **Pub/Sub**: clients that subscribe to a channel and just *listen*. It's where I spent a day hunting a bug that turned out not to be in the server at all, and where re-reading the server found two that were.

See you in Part 8! 👋

---

*🧭 Building MyRedis, the series:*
1. [I Built My Own Redis to See What Happens When You Type SET](https://medium.com/@bpoyeka1/i-built-my-own-redis-to-see-what-happens-when-you-type-set-d0a846e735b7)
2. [Teaching My Redis Clone to Read RESP, the Language Every Redis Client Speaks](https://medium.com/@bpoyeka1/teaching-my-redis-clone-to-read-resp-the-language-every-redis-client-speaks-1d9851d1ae79)
3. [From if/elif to a Command Registry: How My Redis Clone Runs SET, GET and INCR](https://medium.com/@bpoyeka1/from-if-elif-to-a-command-registry-how-my-redis-clone-runs-set-get-and-incr-377e9ab7395a)
4. [How My Redis Clone Forgets: Expiring Keys Lazily and in the Background](https://medium.com/@bpoyeka1/how-my-redis-clone-forgets-expiring-keys-lazily-and-in-the-background-d6c0cc76a461)
5. [Adding Lists and Sets to My Redis Clone, and the Queue That Slowed Down as It Grew](https://medium.com/@bpoyeka1/adding-lists-and-sets-to-my-redis-clone-and-the-queue-that-slowed-down-as-it-grew-a993aa843ec3)
6. [Surviving a Restart: How My Redis Clone Saves Every Write to an Append-Only File](https://medium.com/@bpoyeka1/surviving-a-restart-how-my-redis-clone-saves-every-write-to-an-append-only-file-34a62dd38a63)
7. **Rewriting the Append-Only File: How My Redis Clone Turned 6 MB of History into 42 Bytes** ← you are here
8. [Pub/Sub in My Redis Clone: the Bug That Wasn't in the Server, and the Two That Were](https://medium.com/@bpoyeka1/pub-sub-in-my-redis-clone-the-bug-that-wasnt-in-the-server-and-the-two-that-were-357e97615926)
