# From if/elif to a Command Registry: How My Redis Clone Runs SET, GET and INCR

![Cover: "From if/elif to a command registry: how my Redis clone runs SET, GET and INCR", with the subtitle "One dictionary, 24 commands, and the error message that gave away my Python". A card on the right shows what happened when I sent GET with no key. Before: "ERR WRONGTYPE StringCommands.do_get() missing 1 required positional argument: 'key'". After: "ERR wrong number of arguments for 'get' command"](images/part3-cover.png)

### Part 3 of "Building MyRedis": one dictionary, 24 commands, and the error message that gave away my Python

---

At the end of Part 2, my server could read a command perfectly. It knew that `*3\r\n$3\r\nSET...` meant the three words `SET`, `user:1` and `Bhargavi`.

And then it replied `+OK` to everything. 😄

That was the Phase 2 placeholder. `SET`? OK. `GET`? OK. `PLEASE DELETE EVERYTHING`? Also OK. The server could **read** the order, but nobody in the kitchen knew how to **cook** it.

This part is about the kitchen. How does the word `INCR` turn into "find this key, add 1, save it"? How do you add 24 commands without one giant, scary function? And what should happen when someone asks for something that doesn't make sense, like adding 1 to a name?

While writing it, I sent my server a few deliberately silly commands. One of its error messages gave away a lot more about my Python code than it should have.

---

## The obvious way: a wall of if/elif 🧱

The first idea anyone has (I certainly did) is a big chain of checks:

```python
if name == b"SET":
    ...store the value...
elif name == b"GET":
    ...look it up...
elif name == b"INCR":
    ...add one...
elif name == b"DEL":
    ...
```

It works. For three commands, it's even fine.

But every new command means **editing the same function again**, and it keeps growing. My notes from September say exactly that: *"The command handler used a giant if/elif chain. Adding new commands required modifying the handler."*

A small confession: that version **never made it into git**. By the time I committed Phase 3 on 2 September, I'd already replaced it. So the snippet above is a sketch of its shape, not my real code.

## The registry: a dictionary of commands 📒

Here's what replaced it. Back to the restaurant: the waiter doesn't need to know how to cook pasta. There's a **board in the kitchen** that says "pasta → station 3, soup → station 1". The waiter reads the order, checks the board, and hands it to the right station.

In Python, that board is just a **dictionary**. The key is the command's name, and the value is **the function that runs it**:

```python
self._commands = {
    b"SET":   self.string.do_set,
    b"GET":   self.string.do_get,
    b"INCR":  self.string.do_incr,
    b"LPUSH": self.list.do_lpush,
    # ...24 entries in total today
}
```

A Python function is a value like any other, so you can store it in a dictionary and call it later. That's the whole trick. (This is often called a **registry**, or a **dispatch table**.)

![How a command finds its code. The parsed command [b"incr", b"visits"] comes in from RESP. The registry, a dictionary with 24 entries such as b"SET" to do_set, b"GET" to do_get, b"INCR" to do_incr and b"LPUSH" to do_lpush, maps the name to a function. The server calls do_incr(b"visits"), which returns 1. Steps: 1, upper-case the name so incr, INCR and InCr all work; 2, look it up, and if it's not there, reply ERR Unknown command; 3, call the function with the rest of the parts as its arguments](images/part3-registry.png)

Running a command takes three steps:

```python
name = command_parts[0].upper()            # b"incr" -> b"INCR"
handler = self._commands.get(name)         # find the function, or None
if handler is None:
    raise ValueError(f"Unknown command: {name.decode()}")
return await handler(*command_parts[1:])   # call it with the rest
```

That last line has a little Python magic in it. The `*` **unpacks** the list. If the command was `[b"SET", b"user:1", b"Bhargavi"]`, then `handler(*command_parts[1:])` is the same as writing `do_set(b"user:1", b"Bhargavi")`.

Adding a new command is now **one new function plus one line in the dictionary**. Nothing else changes. MyRedis has 24 commands in its registry today, and adding them never meant touching the dispatch code above.

> **Lesson:** when you find yourself writing the same `if name == ...` over and over, a dictionary of functions is often the cleaner way. The decision becomes **data**, and data is easy to add to.

## What the commands actually do ⚙️

Most commands are short. `GET` is basically:

```python
async def do_get(self, key):
    return self.storage.get(key)    # the value as bytes, or None
```

and Part 2's encoder turns whatever comes back into RESP. `bytes` become a bulk string, `None` becomes `$-1` (nil), a number becomes `:1`.

The interesting one is **`INCR`**, which adds 1 to a number. Here's the catch: **MyRedis stores every value as bytes**, text basically. There's no separate "number" type. So `INCR visits` has to:

1. read the value, say `b"41"`
2. check that it looks like a whole number
3. turn it into the number 41, add 1
4. store `b"42"` back as text, and reply `:42`

If the key doesn't exist yet, it starts from 0, so the first `INCR` on a new key replies `:1`. I measured both cases: `SET n 10` then `INCR n` gave `:11`, and `INCR fresh` on a new key gave `:1`.

And if the value isn't a number at all?

```
SET name Bhargavi
INCR name     →   -ERR Value is not an integer
```

Good. That's the error I expected. But it made me wonder: **what exactly counts as "a number" here?**

### Python's int() is too generous 🎁

Step 2 used Python's `int()` to decide. If `int()` didn't complain, it was a number.

So I tried a few values that a person might *read* as numbers, but that aren't plain digits:

- `" 10 "` (with spaces around it) → `INCR` replied **11**
- `"1_000"` → **1001**
- `"+5"` → **6**
- `"٣"` (the digit three in Arabic-Indic script) → **4**

All four came from `int()` being helpful. Python allows spaces around a number, underscores as separators (`1_000` is a perfectly good Python number), a plus sign, and **digits from other writing systems**.

That's lovely in a Python program. In a database it's a problem. If some other program stored `"1_000"` as a label, my server would quietly turn it into the number 1001 and **overwrite the original text**. A store that holds your data as text shouldn't be guessing what you meant.

So now `INCR` only accepts **an optional minus sign followed by the ASCII digits 0 to 9**, nothing else:

```python
_INTEGER = re.compile(rb"-?[0-9]+")

if not _INTEGER.fullmatch(current):
    raise ValueError("Value is not an integer")
new_value = int(current) + amount
```

The `re.compile` line is a **regular expression**: a tiny pattern language for text. `-?` means "maybe a minus sign", `[0-9]+` means "one or more digits from 0 to 9", and `fullmatch` means the **whole** value has to fit the pattern, not just part of it.

> **Lesson:** a library function that's "helpful" in one context can be wrong in another. `int()` is built to be kind to Python programmers. A database should be strict about what it accepts.

## One key, one type: WRONGTYPE 🏷️

MyRedis can store more than text. A key can also hold a **list** (Part 5 covers those). So what happens if you ask for a list as if it were a string?

```
LPUSH mylist a
GET mylist    →   -ERR WRONGTYPE Key 'mylist' holds a list, not a string
```

That's the **WRONGTYPE** error: "this key exists, but it's the wrong kind of thing for that command". `INCR mylist` gives the same error.

Under the hood, it's two steps. The storage code raises Python's built-in **`TypeError`** when the types don't match. Then the server, in `src/server.py`, catches it on the way out:

```python
except TypeError as e:
    response_data = ValueError(f"WRONGTYPE {str(e)}")
```

**Every `TypeError` becomes a `WRONGTYPE` error.** I added that line on 3 September and didn't think about it again. You can probably guess where this is going. 👇

---

## Re-reading my own code: the error that gave away my Python 🕵️

While testing for this post, I sent commands with the **wrong number of arguments**. `GET` with no key. `GET` with two keys. `PING` with an extra word. Here's what came back:

```
GET       →  -ERR WRONGTYPE StringCommands.do_get() missing 1 required positional argument: 'key'
PING x    →  -ERR WRONGTYPE StringCommands.do_ping() takes 1 positional argument but 2 were given
```

Two things are wrong here.

**1. It says WRONGTYPE, but there's no type problem.** There isn't even a key involved. I just forgot an argument.

**2. It shows my internals to anyone who connects.** `StringCommands.do_get()` is the name of a Python method inside my server. A user shouldn't need to know, or be able to see, how my code is organised.

### How did that happen?

Remember the magic line, `handler(*command_parts[1:])`? It hands **all** the remaining words to the function, however many there are. If there are too few or too many, Python itself complains, and the complaint it raises is... a **`TypeError`**.

So the chain went:

1. `GET` arrives with no key.
2. The server calls `do_get()` with nothing.
3. Python raises `TypeError: do_get() missing 1 required positional argument`.
4. The server sees a `TypeError` and labels it **WRONGTYPE**.

Each step makes sense on its own. Together, they produce a misleading error message that leaks my code's internals. I'd let Python's function rules quietly do the job of **checking the command**, and never noticed, because I never sent a command with a missing argument.

### The fix: check the count before calling 🧮

Python can tell you whether some arguments **would** fit a function, without calling it. `inspect.signature(handler)` describes what the function accepts, and `.bind(...)` tries the arguments against that description:

```python
try:
    inspect.signature(handler).bind(*command_parts[1:])
except TypeError:
    raise ValueError(
        f"wrong number of arguments for '{name.decode().lower()}' command"
    )
```

It's like checking that a key fits the lock before you turn it. If the count is wrong, the user gets a clear, honest error, and no Python names leak out. Because it lives in the one place where every command passes through, it covers all 24 commands at once. That's another win for the registry.

Here are the measured results, before and after:

![What I sent and what came back, one run each, before and after this part's fixes. INCR on values that aren't plain numbers: " 10 " with spaces gave 11 before and "not an integer" after; "1_000" gave 1001 before and "not an integer" after; "+5" gave 6 before and "not an integer" after; the Arabic-Indic digit three gave 4 before and "not an integer" after. Wrong number of arguments: GET with no key gave "WRONGTYPE StringCommands.do_get() missing 1 required positional argument: 'key'" before and "wrong number of arguments for 'get' command" after; PING x gave "WRONGTYPE StringCommands.do_ping() takes 1 positional argument but 2 were given" before and "wrong number of arguments for 'ping' command" after](images/part3-results.png)

I added 12 tests for these cases. Against the old code, **9 of the 12 fail**. The other 3 check things that already worked (`"1.5"`, an empty value, and plain negative numbers), so they're there to stop those breaking later. The whole suite now has **96 tests, all passing**.

> **Lesson:** "catch every exception of type X and call it Y" is a guess about where X comes from. Python raises `TypeError` for lots of reasons, not just the one I had in mind.

> **Lesson:** an error message is part of your interface. It should describe the user's mistake in the user's words, not your code's.

---

## Being honest 🙋

- **`SET` quietly joins extra words into the value.** `SET greeting hello world` stores `"hello world"`. That was on purpose, so my interactive client could store values with spaces. But it also means `SET k hello PX 5000` stores the value **`"hello PX 5000"`** (measured), because MyRedis doesn't know the `PX` option and treats it as part of the value. I haven't changed this yet. The proper fix is probably for the client to understand quotes, so the server can be strict. I'll come back to it.
- **Other `TypeError`s still become WRONGTYPE.** I fixed the argument-count case, but if some other part of my code raised a `TypeError` by mistake, it would still be reported as a type problem. A tidier fix would be a WRONGTYPE error of my own, raised only for real type mismatches.
- **The WRONGTYPE message uses Python's type names.** Setting a key with `SET` and then calling `SADD` on it says the key "holds a bytes, not a set". "bytes" is Python talk, the same kind of leak as above, just smaller.
- **Every error starts with `ERR`.** So WRONGTYPE comes out as `ERR WRONGTYPE ...`: two labels on one error.
- **I haven't compared any of this with real Redis.** Every result here is from MyRedis on my laptop, one run per input.

## Where we are 🗺️

- ✅ 24 commands, looked up in one dictionary instead of a chain of `if`s
- ✅ command names work in any case: `set`, `SET`, `SeT`
- ✅ `INCR` only accepts plain whole numbers, not whatever Python's `int()` allows
- ✅ WRONGTYPE when a key holds the wrong kind of value
- ✅ fixed: a wrong argument count gets a clear error instead of a fake WRONGTYPE that shows Python internals
- ✅ 96 tests passing

Next, my keys learn to **forget**. In **Part 4**, I add expiry ("delete this key in 60 seconds") and look at the two ways a server can clean up expired keys. And it turns out one of today's commands, `INCR`, had a nasty habit when it met a key with an expiry.

See you in Part 4! 👋

---

*🧭 Building MyRedis, the series:*
1. [I Built My Own Redis to See What Happens When You Type SET](https://medium.com/@bpoyeka1/i-built-my-own-redis-to-see-what-happens-when-you-type-set-d0a846e735b7)
2. [Teaching My Redis Clone to Read RESP, the Language Every Redis Client Speaks](https://medium.com/@bpoyeka1/teaching-my-redis-clone-to-read-resp-the-language-every-redis-client-speaks-1d9851d1ae79)
3. **From if/elif to a Command Registry: How My Redis Clone Runs SET, GET and INCR** ← you are here
4. [How My Redis Clone Forgets: Expiring Keys Lazily and in the Background](https://medium.com/@bpoyeka1/how-my-redis-clone-forgets-expiring-keys-lazily-and-in-the-background-d6c0cc76a461)
