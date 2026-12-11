# When Memory Runs Out: How My Redis Clone Picks Which Keys to Forget

![Cover: "When memory runs out: how my Redis clone picks which keys to forget", with the subtitle "An LRU list, a memory check that read every key on every write, and evicted keys that came back after a restart". A card on the right shows the cost of one SET with eviction on, measured in-process: with 1,000 keys, 0.38 ms before the fix and 2.2 microseconds after; with 100,000 keys, 47 ms before and 2.3 microseconds after; with 500,000 keys, 237 ms before and 3.7 microseconds after](images/part9-cover.png)

### Part 9 of "Building MyRedis": an LRU list, a memory check that read every key on every write, and evicted keys that came back after a restart

---

MyRedis keeps everything in memory. That's what makes it fast, and it's also a promise it can't keep forever. Keep adding keys and, sooner or later, the computer runs out of RAM.

Real caches have an answer: when memory is full, **throw something away**. The trick is choosing *what*. Throw away the wrong key and the next request misses the cache and goes off to the slow database. Choose well and nobody notices.

MyRedis has a memory limit (100 MB in `main.py`) and a policy called **LRU** for choosing what to forget. In this part I explain how it works, show it working, and then show what I found when I re-read it. The memory check behind it **read every single key on every write**. With half a million keys, one `SET` took **237 milliseconds**. It also quietly undid the queue speed-up from Part 5. And when I restarted the server, **the keys it had evicted came back**.

---

## LRU: forget whatever you haven't touched for longest 📚

Picture a small bookshelf with room for three books. Every time you read a book, you put it back at the **right-hand end**. So the left end always holds the book you've gone longest without touching.

When a new book arrives and the shelf is full, you give away the book on the **far left**. That's **LRU**: *least recently used*. The bet is that if you haven't needed something for a while, you probably won't need it soon.

MyRedis keeps its shelf in a plain Python dictionary. Since Python 3.7, a dict remembers the **order keys were added**. So "move to the right-hand end" is just: delete the key, and add it again.

```python
def update_lru(self, key: bytes) -> None:
    if key in self._lru:
        del self._lru[key]      # take the book off the shelf...
    self._lru[key] = None       # ...and put it back at the right-hand end
```

Every `GET`, `SET` and so on calls this for the key it touches. The oldest key is always the **first** one in the dict.

### Watching it choose 👀

To see it work, I started MyRedis with a tiny limit: room for exactly **three keys** with 100-byte values. Then:

```
SET a (100 bytes)   →  OK
SET b (100 bytes)   →  OK
SET c (100 bytes)   →  OK
GET a               →  (read a, so it moves to the right-hand end)
SET d (100 bytes)   →  OK      the shelf is full: something has to go
alive:  a, c, d
```

`b` was evicted, not `a`. `a` was older, but it had just been **read**, so it was safe. That's LRU doing its job.

![How LRU picks which key to forget, with room for three keys. The keys are kept in a Python dict in order of last use, oldest on the left. After SET a, SET b, SET c the order is a, b, c. GET a moves a to the right-hand end: b, c, a. SET d makes the shelf too full, so the oldest key, b, is evicted, leaving c, a, d. Measured on a live server: alive afterwards were a, c and d](images/part9-lru.png)

---

## How full is "full"? 📏

To know when it's over the limit, MyRedis has to know how much memory each key uses. It **guesses**:

```
size of a key  =  length of the key  +  length of the value  +  64 bytes
```

That 64 is a rough allowance for Python's own bookkeeping. I wanted to know how rough, so I stored 100,000 keys three times, with different value sizes. Each time I compared the guess with what Python actually allocated, using `tracemalloc` (Python's built-in memory tracer):

```
10-byte values:     guess   8.3 MB,  actual  19.3 MB   (2.33×)
100-byte values:    guess  17.3 MB,  actual  28.2 MB   (1.63×)
1,000-byte values:  guess 107.3 MB,  actual 118.2 MB   (1.10×)
```

The guess is **always too low**, and worst for small values, where Python's overhead per key is far more than 64 bytes. So a "100 MB" limit full of small keys really means something like **230 MB**. I haven't fixed this one. A better guess would need measuring Python's real per-object costs, and those depend on the Python version.

> **Lesson:** a memory limit is only as good as the way you count. Measure the counter before you trust the limit.

---

## Re-reading my own code: the check that read every key 🐢

Here's where eviction happens. After every write, `Storage` calls `evict()`, and the first thing `evict()` did was this:

```python
def evict(self, data):
    if self.max_memory <= 0:
        return 0
    # Recalculate memory to ensure it's accurate
    self.recalculate_memory(data)       # ← loops over EVERY key
    if self._current_memory <= self.max_memory:
        return 0
    ...
```

`recalculate_memory` walks through **every key in the database** and adds up their sizes. And this runs on **every write**. One `SET` with a million keys stored means a million size calculations, just to decide that nothing needs evicting.

It's like recounting every book in the library each time someone returns one, just to check there's still room.

I timed 1,000 `SET`s (100 once the dataset got big, because it got so slow) with the limit at 100 MB, as in `main.py`, and again with no eviction policy:

```
keys stored   no eviction   eviction on
    1,000       1.0 µs        378.6 µs
   10,000       1.2 µs      3,133.0 µs
  100,000       1.7 µs     47,412.2 µs    (47 ms)
  500,000       2.0 µs    236,552.3 µs    (237 ms)
```

With 500,000 keys, every `SET` took about **a quarter of a second**. And since MyRedis runs on one event loop (Part 1), **every other client waited too**.

### It undid Part 5, too 🔁

In Part 5, I swapped Python lists for `deque`s so `LPUSH` and `LPOP` stayed fast however long the queue got. But with eviction on, every `LPUSH` did this:

```python
self._eviction_policy.subtract_memory(key, lst)   # measure the WHOLE list...
self._eviction_policy.add_list_memory(key, lst)   # ...and measure it again
```

Both lines walk through **every item in the list**. So I filled one list with 10,000 jobs:

```
eviction off:  10,000 LPUSHes took  0.03 s
eviction on:   10,000 LPUSHes took 30.37 s      (5.5 ms per push at the end)
```

**A thousand times slower.** The Part 5 fix was real, but `main.py` always turns eviction on, so a real server never got the benefit.

### Why the recount was there 🩹

I think I know why I wrote it. The recount was a **plaster over sloppy counting**. When I looked closely, the running count was wrong in at least three ways:

- That `LPUSH` code subtracts the list's size and adds it back **after** the new item is already in, so the change is zero. A growing list never grew in the count.
- Overwriting a key **added** the new value's size without **subtracting** the old one.
- Keys deleted by the cleanup loop (Part 4) were never subtracted, and never taken off the LRU shelf.

That last one leaks. I stored 100,000 keys that expire after 1 second and let the cleanup run:

```
cleanup removed 100,000 keys
keys left:          0
LRU entries left:   100,000      ← still on the shelf
used_memory:        7,188,890    ← still counted
```

The recount hid all of this, by throwing away the running count and starting over on every write. The count was right, but very expensive.

### The fix: count each change, not everything 🔧

The fix is to make the running count **exactly right**, so it never needs a recount. The policy now remembers each key's size, and there are three small operations:

```python
def track(self, key, value):          # a key was set or replaced
    size = self._value_size(key, value)
    self._current_memory += size - self._sizes.get(key, 0)
    self._sizes[key] = size

def adjust(self, key, delta):         # items were pushed or popped
    self._current_memory += delta
    self._sizes[key] = self._sizes.get(key, 0) + delta

def forget(self, key):                # a key is gone, for any reason
    self._current_memory -= self._sizes.pop(key, 0)
    self._lru.pop(key, None)
```

- `LPUSH` now calls `adjust` with the size of **just the new items**.
- Replacing a value subtracts the old size, because `track` remembers it.
- The low-level `DataStore` now calls `forget` whenever it deletes a key: on `DEL`, on lazy expiry, and in the cleanup loop.

Calling `forget` twice is harmless, so I didn't have to hunt down every place that already did some of this.

One more change came with it. When eviction does run, it used to copy the **whole** LRU order into a list first, which is another full pass over every key. Now it takes the oldest key straight from the front of the dict.

After the fix, same tests:

```
keys stored   eviction on
    1,000         2.2 µs
   10,000         4.1 µs
  100,000         2.3 µs
  500,000         3.7 µs

full, evicting one key per SET:   8–11 µs per SET
10,000 LPUSHes:                   0.05 s
cleanup of 100,000 keys:          0 LRU entries left, used_memory 0
```

From **237 ms to 3.7 µs** at half a million keys. The cost no longer depends on how many keys there are. A new test checks that after a mix of `SET`, `INCR`, `LPUSH`, `LPOP`, `SADD`, `SREM`, `DEL` and expiry, the running count **exactly matches** a full recount, and that no deleted key is left on the shelf.

> **Lesson:** if a value is expensive to recompute, don't recompute it on every change. Keep it right as you go, and test that it matches the slow way.

---

## The keys that came back after a restart 🧟‍♂️

The bookshelf test had one more surprise. After it, I hard-killed the server and restarted it from its AOF (Part 6):

```
before the restart:  a, c, d
after the restart:   b, c, d
```

**`b`, the key that was evicted, was back. And `a`, the key LRU had deliberately kept, was gone.**

Here's why. The AOF records **writes**: `SET a`, `SET b`, `SET c`, `SET d`. It doesn't record `GET a`, because reads don't change anything. And it didn't record the eviction either. So on restart, replay ran the four `SET`s with eviction still on. Without the `GET`, `a` was the oldest key, and replay evicted **`a`** instead of `b`.

Two fixes:

1. **Write evictions down.** After each command, the server asks the policy which keys it evicted, and logs a `DEL` for each one. The AOF now says what really happened: `SET d`, then `DEL b`.
2. **Don't evict during replay.** The file already records every eviction, so replay turns eviction off and simply follows it.

For the `DEL` to come *after* the command in the file, eviction has to happen *after* the write. `SET` already did that, but `INCR`, `MSET`, `LPUSH`, `RPUSH` and `SADD` checked **before** writing. They all check afterwards now.

```
before the restart:  a, c, d
after the restart:   a, c, d
```

A new test does exactly this sequence and checks the restart. It fails on the old code and passes on the new.

> **Lesson:** if your log only records some of the changes, replaying it can't give you the same state. Anything that changes memory on its own, like an eviction, has to be written down too.

![LRU eviction, measured before and after the fixes. One SET with eviction on and 500,000 keys stored, in-process: 237 ms before, 3.7 microseconds after. 10,000 LPUSHes into one list with eviction on: 30.37 seconds before, 0.05 seconds after. 100,000 expired keys removed by the cleanup loop: before, 100,000 entries were left in the LRU order and used_memory still said 7.2 MB; after, 0 entries and 0 bytes. A hard kill and restart after evicting b with room for three keys: before, b was back and a was gone; after, a, c and d, the same keys as before the restart. The memory estimate against what Python really allocated: 1.10 to 2.33 times too low, not fixed](images/part9-results.png)

---

## Being honest 🙋

- **The memory guess is too low**: by 1.10× to 2.33× in my three tests, worst with small values. A "100 MB" limit can mean much more real memory. Not fixed.
- **The speed numbers are in-process**, calling `Storage` directly, so they measure the eviction code, not the network. The restart test used a real server process.
- **A value bigger than the whole limit** would evict everything, including itself. I've seen that by reading the code, not by testing it.
- **The AOF now grows by one `DEL` per eviction.** Part 7's rewrite cleans those up, since evicted keys aren't in memory to be written out.
- **LRU is the only policy.** There's no option to evict only keys with an expiry, or to refuse writes when full.
- **Small samples.** The bookshelf and restart tests are one run each; the timings are one run per size, on one laptop. Nothing is compared with real Redis.

## Where we are 🗺️

- ✅ a memory limit, with LRU eviction: the least recently used key goes first
- ✅ fixed: eviction no longer recounts every key on every write (237 ms → 3.7 µs per `SET` at 500,000 keys)
- ✅ fixed: `LPUSH` with eviction on is fast again (30.37 s → 0.05 s for 10,000)
- ✅ fixed: keys removed by expiry no longer leak on the LRU shelf or in the count
- ✅ fixed: evictions are written to the AOF, so a restart keeps the same keys
- ✅ measured: the memory guess is 1.10–2.33× too low (not fixed)
- ✅ 117 tests passing

That's every feature MyRedis has. In **Part 10**, the last one, I check the pieces I added on the final day: `INFO`, Docker and the benchmark. Then I run the benchmark properly, and look back honestly at the whole thing.

See you in Part 10! 👋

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
9. **When Memory Runs Out: How My Redis Clone Picks Which Keys to Forget** ← you are here
10. *Coming soon: Benchmarking my Redis clone honestly, and a look back*
