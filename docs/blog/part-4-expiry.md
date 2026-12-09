# How My Redis Clone Forgets: Expiring Keys Lazily and in the Background

![Cover: "How my Redis clone forgets: expiring keys lazily and in the background", with the subtitle "TTL, two ways to clean up, and four bugs in keys that should have been dead". A card on the right shows a key that expired 1 second ago: SET ghost boo EX 1, wait 1.2 seconds, EXPIRE ghost 100, GET ghost. Before the fix it came back: EXPIRE replied 1 and GET returned "boo". After the fix it stays dead: EXPIRE replies 0 and GET returns nil](images/part4-cover.png)

### Part 4 of "Building MyRedis": TTL, two ways to clean up, and four bugs in keys that should have been dead

---

A cache that never forgets isn't really a cache. It's a slowly growing pile.

Think about what people actually keep in Redis. A login session that should end after 30 minutes. A one-time code that's only valid for 5 minutes. A counter for "how many times did this user try a password in the last minute?" All of these share one rule: **after a while, this should just disappear.**

So this part teaches MyRedis to forget. You can now write:

```
SET otp 482913 EX 300
```

and five minutes later, `otp` is gone.

"Gone" turned out to be more slippery than I expected. When exactly does a key disappear? Who removes it? And what happens if you poke at a key in the gap between "its time is up" and "it's actually been removed"? While re-reading my code for this post, I found **four** places where a dead key didn't act dead. One of them came back to life. 👻

---

## How a key remembers when to die ⏳

Every key in MyRedis is stored with two things: its **value**, and its **expiry time**:

```python
self._data[key] = (value, expiry)    # expiry is a timestamp, or None
```

The expiry is a **timestamp**: a number of seconds counted from a fixed starting point (1 January 1970, which is what Python's `time.time()` uses). Right now that's a number around 1.8 billion. To expire something in 10 seconds, I just store "now + 10":

```python
expiry = time.time() + 10
```

`None` means "no expiry, keep it forever". And checking whether a key has expired is one comparison: **is now later than its expiry time?**

You can ask how long a key has left with the **`TTL`** command ("time to live"). It answers in whole seconds, with two special replies:

- **`-1`**: the key exists, but has no expiry
- **`-2`**: the key doesn't exist (or has already expired)

I checked both: `TTL` on a key without an expiry gave `:-1`, and on a missing key `:-2`.

### Bug 1: the missing second ⏱️

Then I set a key to expire in 10 seconds and immediately asked for its TTL:

```
SET t v EX 10
TTL t        →   :9
```

**9?** I'd *just* said 10.

The answer is in one tiny function. The time left was something like 9.9993 seconds (a few microseconds had passed since the SET), and my code turned that into a whole number with `int()`, which **always rounds down**. So 9.9993 became 9.

My test for this even allowed it: it checked that the TTL was **between 9 and 11**. I'd seen the 9, decided it was "close enough", and widened the test instead of asking why.

The fix is to **round up** with `math.ceil()`. A key with 9.9993 seconds left reports 10, and a key with 0.2 seconds left reports 1 (it isn't gone yet, so 0 would be misleading).

```python
return math.ceil(remaining)    # was: int(remaining)
```

> **Lesson:** a test with a wide tolerance can hide a real bug. If you find yourself writing "between 9 and 11", ask why it isn't exactly 10.

---

## Way 1: lazy expiry, check when you look 🥛

Here's the simplest way to expire keys: **don't do anything until someone asks.** When a command reads a key, it checks the expiry first. If the time is up, it deletes the key right there and pretends it was never found:

```python
def get(self, key):
    entry = self._data.get_entry(key)
    if entry is None or self._data._is_expired(entry):
        if entry is not None:
            self._data.delete_entry(key)   # expired: clean it up now
        return None                        # either way: "not found"
    ...
```

It's like milk in the fridge. You don't check every carton every morning. You check the date **when you pick one up**, and if it's off, it goes in the bin.

This is called **lazy expiry**, and I wanted to see it happen. I stored a key with a 1-second expiry, waited 1.2 seconds, and then peeked directly inside the server's dictionary before and after reading it:

```
after 1.2 s, still in memory?   True
GET lazy                        →  $-1   (nil)
after the GET, still in memory? False
```

So for those 0.2 seconds, the key was **dead but still there**. Then the moment someone looked at it, it was cleaned up and reported as missing. From the outside, it behaved exactly as if it had vanished on time.

### The problem with only being lazy 🗑️

Lazy expiry has one big hole: **a key that nobody ever reads again never gets cleaned up.**

Imagine a million one-time codes, each used once and then forgotten. Every one of them expires, but nobody asks for any of them again, so nobody checks the date. They all sit in memory forever. Expired milk at the back of the fridge that nobody ever picks up.

## Way 2: a background clean-up, every 5 seconds 🧹

So MyRedis also has a **background task**, a loop that runs alongside everything else on the event loop from Part 1. Every 5 seconds it wakes up, finds expired keys, and deletes them:

```python
async def _cleanup_loop(self):
    while True:
        await asyncio.sleep(CLEANUP_INTERVAL)      # 5 seconds
        deleted = self.storage.delete_expired_keys()
```

That `await asyncio.sleep(5)` is the good waiter from Part 1: while the loop waits, everyone else is served normally.

To watch it work, I stored a key with a 1-second expiry and then **never touched it**. I checked the server's memory every 10 ms to see when it actually disappeared. I did this 5 times, starting each run at a different point in the loop's 5-second cycle:

![A key nobody reads: when does it actually leave memory? SET untouched v EX 1, then no reads at all, with the cleanup loop running every 5 seconds, 5 runs. Each key is alive for its first second, then expired but still in memory until the cleanup removes it. The key was removed at 4.87 s in run 1, 3.93 s in run 2, 3.05 s in run 3, 2.12 s in run 4 and 1.23 s in run 5: between 0.23 and 3.87 seconds after it expired](images/part4-cleanup.png)

In all **5 of 5 runs**, the key was removed, between **0.23 and 3.87 seconds** after its expiry. How long it lingered depended only on how long until the cleanup loop's next turn. So with both ways together:

- if someone **reads** an expired key, it's removed at that moment (lazy)
- if **nobody** reads it, it's removed within about 5 seconds (background)

> **Lesson:** lazy expiry keeps the answers correct. Background cleanup keeps the memory tidy. You need both.

### The cost of cleaning up 💸

There's a catch, and it goes right back to Part 1's rule: **never block the event loop.**

To find expired keys, my cleanup loop looks at **every key that exists**, every time. And that look is ordinary, non-awaiting Python code. While it runs, nobody else gets served.

So I measured how long one pass takes, with keys that have an expiry but aren't due yet (the loop checks them all and deletes nothing). 5 passes each, median:

- **100,000 keys:** 3.3 ms per pass
- **1,000,000 keys:** 32.8 ms per pass

Ten times the keys, ten times the time. Then I checked what that does to another client. For 20 seconds, a client sent `PING` over and over and timed every reply:

- **0 keys:** 1,793 PINGs, slowest reply **7.3 ms**
- **1,000,000 keys:** 1,629 PINGs, slowest reply **81.7 ms**, and 3 replies over 10 ms

The typical reply barely changed (median 0.73 ms vs 0.79 ms). But a few unlucky PINGs arrived while the cleanup was mid-scan, and they waited. Roughly one per cleanup pass.

I haven't fixed this one. A better cleanup would look at a **small sample** of keys each time instead of all of them, and that's a bigger change than fits in this post. For now, it's on the list.

---

## Re-reading my own code: keys that wouldn't stay dead 🧟

Lazy expiry has a hidden rule: **every** command that touches a key has to do the expiry check. `GET` does it. `EXISTS` does it. The list commands do it (I checked: an expired list reads back as empty). But "every" is a big word, so I tried the commands that **change** keys, using keys whose time was up but which hadn't been cleaned up yet.

![Four expiry bugs, before and after, one run each. SET t v EX 10 then TTL t straight away: 9 before, a second missing from the start; 10 after. SET hits 0 EX 10, then INCR hits, then TTL hits: -1 before, the expiry was wiped so the counter lives forever; 10 after, the expiry is kept. EXPIRE ghost 100 on an expired key, then GET ghost: before, 1 and then "boo", the dead key came back to life; after, 0 and then nil. DEL old on an expired key: before, 1, "deleted 1 key" that was already gone; after, 0](images/part4-bugs.png)

The TTL one is Bug 1 from earlier. Here are the other three.

### Bug 2: INCR wiped the expiry 🔢

```
SET hits 0 EX 10
INCR hits        →  :1
TTL hits         →  :-1     (no expiry at all!)
```

`INCR` stores the new number by writing the key again, and it wrote it **with no expiry**. One `INCR` and the countdown was gone for good.

This one matters, because "count something, and forget the count after a while" is one of the most common things to do with a key. Imagine a login limit: "at most 5 password attempts per minute". You start a counter that expires after 60 seconds and `INCR` it on every attempt. With this bug, the first `INCR` makes the counter permanent. After 5 wrong passwords, the user is locked out **forever**, not for a minute.

The fix: when `INCR` writes the new value, it keeps the key's existing expiry.

```python
self._data.set_entry(key, str(new_value).encode(), self._data.get_expiry(key))
```

### Bug 3: EXPIRE brought a dead key back 👻

```
SET ghost boo EX 1
(wait 1.2 seconds)
EXPIRE ghost 100   →  :1      ("done, ghost now expires in 100 s")
GET ghost          →  "boo"
```

`ghost` had expired. It should have been gone. But `EXPIRE` only checked whether the key was **still in the dictionary**, which it was, because nothing had cleaned it up yet. So it happily gave the dead key a new 100-second life, and the old value came back.

The fix: before setting a new expiry, check whether the old one has already passed. If it has, the key doesn't exist anymore. Delete it and reply `:0`.

### Bug 4: DEL counted a key that was already gone 🧮

```
SET old v EX 1
(wait 1.2 seconds)
DEL old     →  :1
```

`DEL` replies with **how many keys it deleted**. But `old` had already expired, so from the outside it no longer existed. "Deleted 1 key" is a small lie. Small, but a program that relies on that number would get it wrong. Now `DEL` still removes the leftover entry, but replies `:0`.

### What the three have in common

All three are commands that **write** to a key. The reading commands had the expiry check. The writing ones quietly assumed that "it's in the dictionary" means "it exists". With lazy expiry, those are **not the same thing**: there's always a window where a key is dead but still sitting there.

I added 5 tests for these cases. Against the old code, **4 of the 5 fail**. The fifth checks that `INCR` on an expired key starts again from 1 with no expiry, which already worked. The suite is now **101 tests, all passing**.

> **Lesson:** with lazy expiry, "the key is in my dictionary" and "the key exists" are different questions. Every command, reads **and** writes, has to ask the second one.

---

## Being honest 🙋

- **The cleanup loop still scans every key.** With a million keys that have an expiry, it blocks the server for about 33 ms every 5 seconds, and in my test the slowest PING reply went from 7.3 ms to 81.7 ms. Not fixed yet.
- **The memory counter isn't told about cleanups.** When the background loop deletes a key, it removes it from the dictionary but doesn't update the counter MyRedis uses to decide when memory is full. I spotted this by reading the code and haven't measured the effect. That's for Part 9, on memory limits.
- **Expiry and restarts.** MyRedis saves commands to disk (Parts 6 and 7). How an `EXPIRE` survives a restart is a question for Part 6, and I haven't checked it yet.
- **`time.time()` follows the computer's clock.** If the clock is changed, every expiry moves with it. I haven't tested this.
- **Small samples.** The background-cleanup timing is 5 runs, the cleanup cost is 5 passes per size, and each bug in the table is one run. All on my laptop, and none of it compared with real Redis.

## Where we are 🗺️

- ✅ keys can expire: `SET ... EX`, `EXPIRE`, and `TTL` to check
- ✅ lazy expiry: an expired key is removed the moment someone reads it
- ✅ background cleanup: unread expired keys are removed within about 5 s (5 of 5 runs)
- ✅ measured the price of a full scan: 32.8 ms per million keys
- ✅ fixed: TTL no longer loses a second, `INCR` keeps the expiry, `EXPIRE` can't revive a dead key, `DEL` doesn't count one
- ✅ 101 tests passing

So far every key has held text (and the odd number). In **Part 5**, keys get more interesting: **lists** and **sets**, and why I ended up splitting my storage into separate pieces for each type.

See you in Part 5! 👋

---

*🧭 Building MyRedis, the series:*
1. [I Built My Own Redis to See What Happens When You Type SET](https://medium.com/@bpoyeka1/i-built-my-own-redis-to-see-what-happens-when-you-type-set-d0a846e735b7)
2. [Teaching My Redis Clone to Read RESP, the Language Every Redis Client Speaks](https://medium.com/@bpoyeka1/teaching-my-redis-clone-to-read-resp-the-language-every-redis-client-speaks-1d9851d1ae79)
3. [From if/elif to a Command Registry: How My Redis Clone Runs SET, GET and INCR](https://medium.com/@bpoyeka1/from-if-elif-to-a-command-registry-how-my-redis-clone-runs-set-get-and-incr-377e9ab7395a)
4. **How My Redis Clone Forgets: Expiring Keys Lazily and in the Background** ← you are here
5. [Adding Lists and Sets to My Redis Clone, and the Queue That Slowed Down as It Grew](https://medium.com/@bpoyeka1/adding-lists-and-sets-to-my-redis-clone-and-the-queue-that-slowed-down-as-it-grew-a993aa843ec3)
