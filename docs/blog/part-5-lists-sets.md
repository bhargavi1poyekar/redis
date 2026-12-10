# Adding Lists and Sets to My Redis Clone, and the Queue That Slowed Down as It Grew

![Cover: "Adding lists and sets to my Redis clone, and the queue that slowed down as it grew", with the subtitle "One storage facade, three types, and a queue that got 105 times faster". A card on the right compares draining a 200,000-item queue with LPOP: 12.6 seconds with a Python list before, 0.12 seconds with a deque after, measured as the median of 3 runs](images/part5-cover.png)

### Part 5 of "Building MyRedis": one storage facade, three types, and a queue that got 105× faster

---

Up to now, every value in MyRedis has been a piece of text. `SET user:1 Bhargavi`. `INCR visits`. One key, one string.

That covers a lot. But think about a to-do list, or a queue of emails waiting to be sent, or the set of tags on a blog post. You *could* squash them into one string ("email1,email2,email3") and split it apart every time. But then adding one email means reading the whole thing, changing it, and writing it all back. And two clients doing that at once can overwrite each other.

So real Redis keys can hold **structures**, not just text. In this part, MyRedis learns two of them: **lists** and **sets**.

Adding them made me reorganise how my storage works. And when I measured my brand-new lists for this post, I found that my queue got **slower the longer it was**. A simple pattern, five lines of Python, and draining 200,000 jobs took 12.6 seconds. The fix was a data structure I'd heard of but never really needed before.

---

## Lists: things in order 📋

A **list** keeps values in the order you put them in. You can add to either end and take from either end:

```
RPUSH jobs email resize    →  2        (push on the Right: [email, resize])
LPUSH jobs urgent          →  3        (push on the Left:  [urgent, email, resize])
LRANGE jobs 0 -1           →  urgent, email, resize
LPOP jobs                  →  "urgent" (take from the Left)
```

`LRANGE jobs 0 -1` means "from position 0 to the last one". Negative positions count from the end, so `-1` is the last item.

The most common use is a **queue**. One program `RPUSH`es jobs onto the back, another `LPOP`s them off the front, first in, first out. Like a line at the bakery.

## Sets: things with no duplicates 🏷️

A **set** is a bag of unique values with no order. Adding something that's already there does nothing:

```
SADD tags redis python redis   →  2     (only 2 were new: the second "redis" is ignored)
SISMEMBER tags python          →  1     (yes, it's in there)
SREM tags python               →  1     (removed 1)
```

Sets are perfect for "has this user already voted?" or "which tags does this post have?", where the question is **"is X in here?"**, not "what order were things added?".

Both of these map neatly onto Python: a list holds the values in order, a `set` holds unique values. I measured each command above against MyRedis, and they behaved as shown.

---

## One front desk, three specialists 🏢

With three kinds of values, where does the code for each one live?

My first version had one big `storage.py` doing everything. On 3 September, when lists and sets arrived, I split it up like this:

![One front desk, three specialists, one shared dictionary. Commands such as do_set, do_lpush and do_sadd call the Storage facade, which is one place to call: storage.set, storage.lpush, storage.sadd and so on. Storage passes each call to a specialist: StringStore for GET, SET, INCR and DEL; ListStore for LPUSH, RPUSH, LPOP and LRANGE; SetStore for SADD, SREM and SMEMBERS. All three share one DataStore, a single dictionary of key to value and expiry, where the value is bytes, a list or a set. Because every type lives in the same dictionary, a key name can only mean one thing, which is how a store can tell that a key holds a list, not a set](images/part5-facade.png)

Think of a hotel. Guests talk to **one front desk**. The front desk doesn't clean rooms or cook breakfast. It passes each request to the right specialist. Guests never need to know who those specialists are.

- **`Storage`** is the front desk. This pattern has a name: a **facade**, one simple door in front of a more complicated building. The command code only ever calls `storage.something()`.
- **`StringStore`**, **`ListStore`** and **`SetStore`** are the specialists. Each one knows the rules for one type and nothing else.
- **`DataStore`** is the one dictionary they all share. Every key, whatever its type, lives in the same place.

That last point matters more than it looks. Because there's **one dictionary**, a key name can only mean one thing. If `jobs` is a list, the set code can see that, and it refuses:

```
SADD jobs x   →   -ERR WRONGTYPE Key 'jobs' holds a list, not a set
```

That's the WRONGTYPE error from Part 3, working across types.

(Small confession: this is also the refactor where I lost my Issue 1 fix from Part 2. Moving a lot of code at once is exactly when a few lines go missing.)

> **Lesson:** a facade gives the rest of your code one stable door to knock on. Behind it, you can reorganise freely, as long as the door stays the same.

---

## Re-reading my own code: the queue that slowed down 🐌

To see how lists perform, I used them the way a queue would: fill a list with jobs, then `LPOP` them off one by one until it's empty. Then I made the list bigger and did it again. Here's the time **per LPOP** (median of 3 runs each):

- **10,000 jobs:** 13.3 µs per LPOP
- **50,000 jobs:** 13.3 µs
- **100,000 jobs:** 23.3 µs
- **200,000 jobs:** 63.1 µs

(A µs, a microsecond, is a millionth of a second.)

**The same operation got almost five times slower as the queue grew.** Draining all 200,000 took **12.6 seconds**. Filling the queue from the front with `LPUSH` was worse: one at a time, 200,000 of them took **22.8 seconds**.

And remember Part 1: while Python is busy doing that, the event loop isn't serving anyone else.

### Why? Everyone steps forward 🚶🚶🚶

Here's the line in `list_store.py` that `LPOP` used:

```python
popped.append(value.pop(0))     # take the first item
```

A Python list is stored as **one row of slots, side by side** in memory. That's what makes `my_list[5000]` instant: Python can jump straight to slot 5000.

But it means that when you remove slot 0, there's a gap at the front, and **every other item has to shift one slot to the left** to close it. With 200,000 items, every single `LPOP` moves 199,999 others. `LPUSH` had the same problem in reverse: `insert(0, value)` shifts everyone right to make room.

It's like a queue at the bakery where, each time the first person is served, **everyone else takes one step forward**. Fine with 5 people. Slow with 200,000.

### The fix: a deque 🎟️

Python's standard library has a structure built for exactly this: **`collections.deque`** (pronounced "deck", short for "double-ended queue"). It's designed to add and remove at **both ends** without shifting anything. Think of a bakery with a ticket machine: when number 41 is served, nobody moves. The counter just calls number 42.

The change in `list_store.py` is small:

```python
from collections import deque

new_list = deque()             # was: []
lst.appendleft(v)              # was: lst.insert(0, v)
value.popleft()                # was: value.pop(0)
```

The one thing a deque is *not* good at is jumping into the middle, so `LRANGE` now walks from the front with `itertools.islice` instead of slicing. And two other places that checked "is this value a list?" had to learn that a deque counts too: the memory tracker (Part 9) and the AOF rewrite (Part 7). Without that second one, compacting the AOF file would have **silently skipped every list**. The facade kept most of the change in one file, but not all of it.

![Microseconds per LPOP by queue size, measured, median of 3 runs. Before: 13.3 µs at 10,000 items, 13.3 µs at 50,000, 23.3 µs at 100,000 and 63.1 µs at 200,000. After: 0.60, 0.63, 0.61 and 0.60 µs. Before, each LPOP got slower as the queue grew; after, it stays around 0.6 µs at every size. Total to drain 200,000 items: 12.6 s before, 0.12 s after](images/part5-queue.png)

After the fix, every LPOP takes about **0.6 µs, whatever the size**. Draining 200,000 items went from **12.6 s to 0.12 s**, about 105 times faster. Filling with `LPUSH` went from **22.8 s to 0.14 s**.

> **Lesson:** "it's just a list" hides a question: *which end do you touch?* A Python list is fast at the back and slow at the front. If you need both ends, use a deque.

---

## Two smaller things I fixed on the way 🧹

### An empty push created a key that "existed"

```
LPUSH empty          →  0
EXISTS empty         →  1      (?!)
```

`LPUSH` with no values created an **empty list** and stored it. Now there was a key that `EXISTS` counted, but that held nothing. It even blocked the name: `SADD empty x` then failed with WRONGTYPE, because `empty` "held a list". `SADD` with no members did the same with an empty set.

The fix took no new checking code at all. I changed the command's signature so it **requires** at least one value:

```python
async def do_lpush(self, key, value, *values):   # was: (self, key, *values)
```

and the argument check from Part 3 does the rest. `LPUSH empty` now replies `wrong number of arguments for 'lpush' command`, and nothing is stored. Same for `RPUSH`, `SADD` and `SREM`.

### Error messages with Python in them, again

In Part 3, I noted that WRONGTYPE said a key "holds a bytes". With deques, it would have said "holds a deque", which is even more Python-flavoured. So errors now use plain names: **string**, **list** and **set**.

```
GET jobs   →   -ERR WRONGTYPE Key 'jobs' holds a list, not a string
```

I added 7 tests for this part. Against the old code, **6 of the 7 fail**. The 7th checks that `LRANGE` slicing still works on a deque, so it passes on both. The suite is now **108 tests, all passing**.

---

## Being honest 🙋

- **The expiry check is copied everywhere.** The line that asks "is this key expired?" appears on 13 lines across the three stores. Part 4's bugs came from places that forgot it. A cleaner design would put it in one place in `DataStore`, so no store *can* forget. I haven't done that refactor yet.
- **The memory tracker gets list sizes wrong.** After a push, `ListStore` subtracts the list's *new* size instead of its old one before adding it back. I found this by reading the code and haven't measured it. It's one for Part 9, on memory limits.
- **`LPOP key count` still uses Python's generous `int()`** from Part 3, so `LPOP jobs "1_0"` pops 10. Small, but the same issue.
- **Sets come back in any order.** `SMEMBERS` returns whatever order Python's set happens to use. That's allowed (sets have no order), but it can surprise you.
- **The speed numbers are storage-level**: Python calls on my laptop, without the network in between, 3 runs per size. Not compared with real Redis.

## Where we are 🗺️

- ✅ lists: `LPUSH`, `RPUSH`, `LPOP`, `RPOP`, `LRANGE`
- ✅ sets: `SADD`, `SREM`, `SMEMBERS`, `SISMEMBER`
- ✅ one `Storage` facade in front of three type-specific stores, sharing one dictionary
- ✅ fixed: lists are deques now, so a queue stays fast at any size (12.6 s → 0.12 s for 200,000 items)
- ✅ fixed: pushing nothing is an error, not an empty key
- ✅ WRONGTYPE speaks in string / list / set, not Python class names
- ✅ 108 tests passing

So far, everything lives in memory. If the server stops, it's all gone. In **Part 6**, MyRedis starts writing every change to a file, so it can survive a crash. I tested that by killing it, hard. One failed command turned out to erase everything written after it.

See you in Part 6! 👋

---

*🧭 Building MyRedis, the series:*
1. [I Built My Own Redis to See What Happens When You Type SET](https://medium.com/@bpoyeka1/i-built-my-own-redis-to-see-what-happens-when-you-type-set-d0a846e735b7)
2. [Teaching My Redis Clone to Read RESP, the Language Every Redis Client Speaks](https://medium.com/@bpoyeka1/teaching-my-redis-clone-to-read-resp-the-language-every-redis-client-speaks-1d9851d1ae79)
3. [From if/elif to a Command Registry: How My Redis Clone Runs SET, GET and INCR](https://medium.com/@bpoyeka1/from-if-elif-to-a-command-registry-how-my-redis-clone-runs-set-get-and-incr-377e9ab7395a)
4. [How My Redis Clone Forgets: Expiring Keys Lazily and in the Background](https://medium.com/@bpoyeka1/how-my-redis-clone-forgets-expiring-keys-lazily-and-in-the-background-d6c0cc76a461)
5. **Adding Lists and Sets to My Redis Clone, and the Queue That Slowed Down as It Grew** ← you are here
6. [Surviving a Restart: How My Redis Clone Saves Every Write to an Append-Only File](https://medium.com/@bpoyeka1/surviving-a-restart-how-my-redis-clone-saves-every-write-to-an-append-only-file-34a62dd38a63)
