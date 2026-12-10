# Surviving a Restart: How My Redis Clone Saves Every Write to an Append-Only File

![Cover: "Surviving a restart: how my Redis clone saves every write to an append-only file", with the subtitle "A hard kill, a failed INCR that erased the writes after it, and an expired code that came back". A card on the right shows one failed write, then a crash: SET name Bhargavi, INCR name which errors, SET after, RPUSH jobs email, then a hard kill and restart. Before the fix, 1 of 3 writes came back: after was nil and jobs was empty. After the fix, 3 of 3 writes came back](images/part6-cover.png)

### Part 6 of "Building MyRedis": a hard kill, a failed INCR that erased the writes after it, and an expired code that came back

---

Everything MyRedis knows lives in memory. That's why it's fast. It's also why, until this part, **one restart erased everything**. Close the terminal, and every key you ever set is gone.

For a cache, that might be fine: the real data lives somewhere else. But people also use Redis for things like sessions and queues, where losing everything on a restart hurts.

So MyRedis needed a way to **remember across restarts**. In this part, it writes every change to a file, and reads that file back when it starts. The idea is simple and old, and I liked it a lot once I understood it.

Then I tested it the unfriendly way: run the server as its own process, **kill it with no warning**, start it again, and see what came back. Most things did. But one failed command quietly erased every write that came after it, and a one-time code that had already expired came back to life after the restart.

---

## The idea: write down every change 📓

There are two broad ways to save an in-memory database:

1. Every so often, take a **photo** of everything: write the whole dataset to disk.
2. Keep a **diary**: every time something changes, write one line saying what changed.

MyRedis uses the diary. It's called an **append-only file**, or **AOF**. "Append-only" means the file only ever grows at the end. Nothing in the middle is ever changed.

Think of a shop's paper receipt roll. You could rebuild the day's sales from it by reading every receipt from the top. MyRedis does exactly that. On startup, it reads the AOF from the beginning and **runs every command again**. When it reaches the end, memory is exactly how it was.

And here's my favourite part: the file uses **RESP**, the same format from Part 2. A saved command is literally the bytes a client would have sent. So reading the file back uses the **same parser** I already had. No new format to invent.

![The append-only file, in two moments. Every write is saved as the same RESP bytes a client would send, one after another. While running: 1, a client sends SET user:1 Bhargavi; 2, the server runs it and changes memory; 3, it queues the command in an asyncio.Queue; 4, a writer task appends it to aof.log. After a restart: 1, read aof.log from the start; 2, parse each command with the same RESP parser; 3, run it again, so memory is rebuilt; 4, accept clients as if nothing happened. Below is the start of an AOF file: the RESP bytes for SET user:1 Bhargavi, INCR visits, and RPUSH jobs email resize](images/part6-aof.png)

Only commands that **change** something are saved: `SET`, `DEL`, `INCR`, `LPUSH`, `SADD`, `EXPIRE` and so on. `GET` changes nothing, so writing it down would just make the file bigger.

## Two bugs from my notes, before any of this was committed 🗒️

My notes from September have two AOF bugs. Both were fixed before I committed anything, so you won't find them in git, but they taught me the most.

**Issue 9: writing to the file froze the server.** My first version wrote each command to the file right inside the command handler, with a plain `f.write()`. That's Part 1's trap exactly: a slow, non-awaiting line of code that makes every other client wait. My fix was to put each command on an **`asyncio.Queue`** and have a separate **writer task** take them off the queue and write them. The client gets its `+OK` straight away, and the writing happens a moment later.

**Issue 10: `flush()` hung forever.** To be sure everything had reached the file, I wrote a `flush()` that waits until the queue is empty, using `queue.join()`. And it never returned. It turns out `join()` doesn't wait for the queue to be *empty*. It waits until every item has been **marked as done**, with `queue.task_done()`. My writer took items off the queue but never said "done". The fix is to call `task_done()` in a `finally` block, so it happens even if a write fails:

```python
data = await self._write_queue.get()
try:
    f.write(data)
    f.flush()
finally:
    self._write_queue.task_done()   # always, or join() waits forever
```

> **Lesson:** `asyncio.Queue.join()` counts `task_done()` calls, not items removed. Every `get()` needs a matching `task_done()`.

---

## The crash test 💥

To test this properly, I didn't want to stop MyRedis politely. A polite shutdown gives the code a chance to tidy up. A real crash (a power cut, an out-of-memory kill, a bug) doesn't.

So I wrote a small script that:

1. starts MyRedis as **its own process**, with its own AOF file
2. sends it some commands over the network
3. **kills it instantly** (on Windows, `TerminateProcess`: no warning, no clean-up)
4. starts it again from the same AOF file, and asks for the data back

First, the happy case. I sent 6 writes: a `SET`, three `INCR`s, an `RPUSH` and an `SADD`. Then I killed it.

```
start 2: replayed=6
GET user:1        →  "Bhargavi"
GET visits        →  "3"
LRANGE jobs 0 -1  →  email, resize
SMEMBERS tags     →  redis, python
```

**6 of 6 commands came back**, from a 212-byte file. MyRedis survived being killed. 🎉

Then I tried two less friendly cases.

## Re-reading my own code: the failed write that erased the future 🕳️

Here's what my server did with each command, in `server.py`:

```python
if self.aof:
    await self.aof.log_command(command_parts)     # 1. write it down
response_data = await self.command_handler.execute(command_parts)   # 2. run it
```

It **wrote the command down first, then ran it**. That's fine when the command works. But what if it fails?

So I tried it:

```
SET name Bhargavi                  →  OK
INCR name                          →  ERR Value is not an integer
SET after "I was written after the error"  →  OK
RPUSH jobs email                   →  1
```

Then: hard kill, restart.

```
start 2: replayed=1
GET name          →  "Bhargavi"
GET after         →  nil
LRANGE jobs 0 -1  →  (empty)
```

**Only 1 command came back.** The two writes that happened *after* the error were gone, even though the client had been told `OK` for both.

Here's what happened, step by step:

1. `INCR name` failed, but it had **already been written** to the AOF.
2. On restart, replay ran the file from the top: `SET name Bhargavi`, fine.
3. Then `INCR name` again. It failed again, because the name still isn't a number.
4. And replay's error handling did this:

```python
except Exception as e:
    logger.error(f"Error replaying command: {e} (skipping)")
    # We can't easily skip one command because the reader is already past it.
    break
```

The log message says **"skipping"**, but the code says **`break`**: stop replaying, right here. Everything after the failed `INCR` was never read.

The comment explains why I wrote `break`: *"we can't easily skip one command because the reader is already past it."* Reading it again, I think the reasoning is **backwards**. The reader being past the failed command is exactly what makes skipping easy. The next read starts at the next command. There's nothing to undo.

(Compare that with Part 2. There, the server hit **broken bytes** and genuinely didn't know where the next command started, so stopping was right. Here, the bytes were fine. Only *running* the command failed.)

### Two fixes, one for each half 🔧

**1. Only write down what worked.** The server now runs the command first, and logs it only if it succeeded:

```python
response_data = await self.command_handler.execute(command_parts)
if self.aof:
    await self.aof.log_command(command_parts, storage=self.storage)
```

A failed write never reaches the file, so it can never be replayed.

**2. If a command fails during replay anyway, skip it and keep going.** Replay now tells the two kinds of problem apart:

- the file can't be **parsed** (broken bytes) → stop, just like Part 2
- a command parses fine but **fails to run** → log it, skip it, carry on with the next one

With both fixes, the same crash test brought back **3 of 3 writes**, and the failed `INCR` isn't in the file at all.

> **Lesson:** a log should record what **happened**, not what was **attempted**. Write it down after it succeeds.

---

## The one-time code that came back from the dead 🧟

Part 4 was all about expiring keys. So I wondered: what happens to an expiry across a restart?

```
SET otp 482913 EX 2        (a one-time code, valid for 2 seconds)
SET session abc EX 10
(wait 3 seconds)
GET otp                    →  nil      (expired, correctly)
TTL session                →  7
```

Then: hard kill, wait 2 seconds, restart.

```
GET otp        →  "482913"
TTL otp        →  2
TTL session    →  10
```

**The expired code was back**, with a fresh 2 seconds to live. And the session, which had 7 seconds left before the crash (and should have had about 5 after the 2-second wait), had **10** again.

The reason is in the AOF itself. The file said `SET otp 482913 EX 2`, which means "expire **2 seconds from now**". But "now" means **whenever the line is read**. On restart, replay read it again, and the 2-second countdown started over.

It's like a note on the fridge that says "eat within 2 days", with no date on it. Every time someone reads it, they think they've got 2 more days.

### The fix: write the date, not the countdown 📅

The fix is to save the **exact moment** the key should die, not how long it had left. After any command that sets an expiry, MyRedis now writes one extra command to the AOF:

```
PEXPIREAT otp 1796796684185
```

That big number is the expiry time in **milliseconds since 1 January 1970** (the `P` is for milliseconds). It's a fixed point in time, so it means the same thing whenever it's read. On replay, the `SET ... EX 2` runs first and starts a fresh countdown, and then the `PEXPIREAT` right after it puts the real expiry time back.

The same crash test now gives:

```
GET otp        →  nil      (stays expired)
TTL session    →  5        (the real time left)
```

![Crash, restart, and what came back, measured. MyRedis was run as its own process, hard-killed, and restarted from its AOF, one run each before and after the fixes. 6 writes then a kill: 6 of 6 replayed both before and after. SET name Bhargavi, a failed INCR name, 2 more writes, then a kill: before, 1 command replayed, because replay stopped at the failed INCR and the 2 later writes were lost; after, 3 of 3 writes came back and the failed INCR was never saved. SET otp 482913 EX 2, wait 3 seconds so it expires, kill, wait 2 seconds, restart: before, "482913" was back with a fresh 2-second TTL; after, nil, it stays expired. SET session abc EX 10, TTL 7 just before the kill, restart 2 seconds later: before, TTL 10 because the countdown restarted; after, TTL 5, the real time left](images/part6-crash.png)

I added 3 tests that cover these cases, and updated the AOF rewrite test, because the rewrite (Part 7) now saves expiry times the same way. Against the old code, all 4 fail. The suite is now **111 tests, all passing**.

> **Lesson:** anything you save for later should be true **whenever it's read**. "In 2 seconds" isn't. "At 14:31:07" is.

---

## How safe is "saved"? 💾

One more measurement, because "written to a file" is less final than it sounds.

When a program writes to a file, the operating system usually holds the data in **memory** for a moment and puts it on the disk a little later, because that's much faster. If the *program* crashes, that's fine: the OS still has the data. That's why my kill test worked. But (as I understand it, I haven't pulled the plug to check) if the *whole computer* loses power before the OS writes to disk, the last few changes could be lost.

`os.fsync()` tells the OS: **put it on the disk now, and wait until it's there.** MyRedis has an `fsync` option for this, off by default. I timed 2,000 writes each way on my laptop:

- **write, without fsync:** median **0.004 ms**
- **write + fsync:** median **2.9 ms** (slowest 18.7 ms)

That's around **700 times slower**. And here's the catch from Part 1: my writer task calls `fsync` **directly on the event loop**. The queue moved the writing out of the command handler, but it's still the same single thread. So with `fsync` on, each write freezes **every** client for about 3 ms.

I haven't fixed this one. With `fsync` off (the default), each write costs 0.004 ms, and the queue does its job. With it on, the fix would be to run the disk write in a separate thread (`asyncio.to_thread`), so the event loop can keep serving while the disk catches up.

> **Lesson:** moving work into a background *task* doesn't make it non-blocking. If the work itself never `await`s, it still blocks everyone. A task isn't a thread.

---

## Being honest 🙋

- **`fsync` mode blocks the event loop**, about 2.9 ms per write (median of 2,000), as measured above. Not fixed. It's off by default.
- **I haven't tested a real power cut.** My crash test kills the process, not the machine. What survives a power loss depends on the OS and the disk, and I haven't measured it.
- **A half-written last command.** If the server dies in the middle of writing one command, the file ends with half a command. Replay sees the file end early and stops there, so only that last command is lost. I've reasoned this through from the code but haven't built a test for it.
- **The file grows forever.** Increment one counter a million times and the AOF holds a million `INCR`s, even though one `SET` would do. My repo's own `aof.log` is about 1.1 MB. That's what Part 7 is about.
- **Small samples.** Each crash scenario is one run. The `fsync` timing is 2,000 writes on one laptop with one disk. None of it compared with real Redis.

## Where we are 🗺️

- ✅ every successful write is saved to an append-only file, in RESP
- ✅ on startup, MyRedis replays the file and rebuilds memory
- ✅ survives a hard kill: 6 of 6 commands came back
- ✅ fixed: a failed write is no longer saved, and replay skips a bad command instead of stopping
- ✅ fixed: expiry is saved as an exact time, so a restart can't bring back an expired key
- ✅ measured: `fsync` makes each write about 700× slower (0.004 ms → 2.9 ms)
- ✅ 111 tests passing

Next: the diary gets long. In **Part 7**, I teach MyRedis to rewrite its AOF, turning a million `INCR`s back into one line, without stopping the server.

See you in Part 7! 👋

---

*🧭 Building MyRedis, the series:*
1. [I Built My Own Redis to See What Happens When You Type SET](https://medium.com/@bpoyeka1/i-built-my-own-redis-to-see-what-happens-when-you-type-set-d0a846e735b7)
2. [Teaching My Redis Clone to Read RESP, the Language Every Redis Client Speaks](https://medium.com/@bpoyeka1/teaching-my-redis-clone-to-read-resp-the-language-every-redis-client-speaks-1d9851d1ae79)
3. [From if/elif to a Command Registry: How My Redis Clone Runs SET, GET and INCR](https://medium.com/@bpoyeka1/from-if-elif-to-a-command-registry-how-my-redis-clone-runs-set-get-and-incr-377e9ab7395a)
4. [How My Redis Clone Forgets: Expiring Keys Lazily and in the Background](https://medium.com/@bpoyeka1/how-my-redis-clone-forgets-expiring-keys-lazily-and-in-the-background-d6c0cc76a461)
5. [Adding Lists and Sets to My Redis Clone, and the Queue That Slowed Down as It Grew](https://medium.com/@bpoyeka1/adding-lists-and-sets-to-my-redis-clone-and-the-queue-that-slowed-down-as-it-grew-a993aa843ec3)
6. **Surviving a Restart: How My Redis Clone Saves Every Write to an Append-Only File** ← you are here
7. [Rewriting the Append-Only File: How My Redis Clone Turned 6 MB of History into 42 Bytes](https://medium.com/@bpoyeka1/rewriting-the-append-only-file-how-my-redis-clone-turned-6-mb-of-history-into-42-bytes-a6fe36608194)
