# Teaching My Redis Clone to Read RESP, the Language Every Redis Client Speaks

![Cover: "Teaching my Redis clone to read RESP, the language every Redis client speaks", with the subtitle "39 bytes, 5 symbols, and the bug that deleted my key". A card on the right shows a SET command with a broken length line "$2x" whose value contains the bytes "*2 $3 DEL $6 victim". Before the fix, the server kept reading, ran DEL victim, and GET victim returned nil. After the fix, the server sends 1 error and hangs up, and GET victim still returns "still here"](images/part2-cover.png)

### Part 2 of "Building MyRedis": 39 bytes, 5 symbols, and the bug that deleted my key

---

At the end of Part 1, my server could **hear** things. A client connected, sent some bytes, and the server got them.

But hearing isn't understanding. If you've ever been handed a stack of paper with no page numbers and no gaps between the letters, you know the problem: **where does one thing end and the next begin?**

That's the question for this part. When a client sends `SET user:1 Bhargavi`, how does the server know it's three words, not two or four? What if the value itself has a space in it, or a newline? What if the bytes arrive in pieces?

Redis answers all of this with a tiny language called **RESP**. It turned out to be the simplest part of the whole project to *learn*, and, as I found while re-reading my code for this post, one of the easiest to get subtly wrong.

By the end of this post, my server had deleted a key that nobody asked it to delete. Then I fixed it.

---

## A protocol is just an agreement 🤝

A **protocol** is a set of rules two programs agree on so they can understand each other. That's all.

Back to our restaurant from Part 1. A waiter doesn't shout orders at the kitchen as one long sentence. They write a **ticket**: "3 items", then each item on its own line. The cook reads the number at the top and knows exactly how many lines to read before the order is done.

**RESP** (REdis Serialization Protocol) works the same way. Every message starts with **one character that says what kind of thing is coming**, and the bigger things say **how long they are** before you read them.

There are only five of these first characters in the version I built:

![A table titled "RESP in five first bytes". Plus sign: simple string, a short status on one line, example +OK. Minus sign: error, one line, example -ERR unknown. Colon: integer, a whole number, example :1. Dollar sign: bulk string, length first then exactly that many bytes, and $-1 means nil, example $8 then Bhargavi. Asterisk: array, a count first then that many items of any type, example *1 then $4 then PING](images/part2-types.png)

`\r\n` is two invisible characters, "carriage return" and "new line". Think of it as **the end of a line** on the ticket.

## The 39 bytes behind one command 🔬

I wanted to see the real thing, not a diagram from memory. So I asked MyRedis's own client to encode `SET user:1 Bhargavi` and printed the bytes it would send:

```
b'*3\r\n$3\r\nSET\r\n$6\r\nuser:1\r\n$8\r\nBhargavi\r\n'   # 39 bytes
```

That looks like noise at first. Here it is, one line at a time:

![The 39 bytes behind SET user:1 Bhargavi, split into lines. "*3": an array of 3 items is coming. "$3": item 1 is a bulk string of 3 bytes, then "SET". "$6": item 2 is 6 bytes, then "user:1", the key. "$8": item 3 is 8 bytes, then "Bhargavi", the value. The server's reply is "+OK", a simple string of 5 bytes. Total: 4 + 4 + 5 + 4 + 8 + 4 + 10 = 39 bytes in, 5 bytes out](images/part2-anatomy.png)

So a command is an **array of bulk strings**. "Here come 3 things. The first is 3 bytes long: SET. The next is 6 bytes long..."

And the replies I measured from my server use the other types:

- `SET` → `+OK\r\n` (simple string)
- `GET user:1` → `$8\r\nBhargavi\r\n` (bulk string)
- `GET` on a key that doesn't exist → `$-1\r\n` (the "nothing here" bulk string, which a client shows as nil)
- `INCR visits` on a new key → `:1\r\n` (integer)

### Why bother with lengths? 📏

Why not just split on spaces, or on new lines?

Because **values can contain anything**. A value might be `"hello world"` (a space), or a whole paragraph (new lines), or the bytes of an image. If the server split on spaces, `SET greeting hello world` would be ambiguous.

With a length up front, the server doesn't look *inside* the value at all. It reads **exactly 8 bytes** and stops. Whatever those 8 bytes are, they're the value. (The fancy name for this is **binary-safe**.)

> **Lesson:** tell the reader how much is coming, and it never has to guess where the data ends. Hold on to that, because the bug later in this post is what happens when that promise breaks.

---

## TCP doesn't deliver messages. It delivers a stream 🚰

Here's something I didn't appreciate until I tested it.

In Part 1, I said TCP is like a phone call. That's true in an important way: **it's a continuous stream of bytes**, not a series of neat envelopes. If a client sends 39 bytes, the server might receive them all at once, or 10 and then 29, or one at a time. TCP only promises they arrive **in order**.

My Phase 1 server did this:

```python
data = await reader.read(1024)   # "give me whatever has arrived, up to 1024 bytes"
```

To see why that's not enough, I wrote a tiny server that does exactly one `read()`, and a client that sends the SET command in two pieces, 0.2 seconds apart. Here's what that one `read()` got:

```
one read() got: b'*3\r\n$3\r\nSE' (10 of 39 bytes)
```

Half a command. A server that treated that as "the command" would try to run `SE`. 🙃

### The fix: let asyncio wait for exactly what you need

RESP makes this easy, because the protocol always tells you what to read next. Either **"read up to the end of this line"** or **"read exactly N bytes"**. asyncio has a method for each:

```python
async def _parse_bulk_string(self, reader):
    line = await reader.readline()            # e.g. b"8\r\n"
    length = int(line.rstrip(b'\r\n'))
    if length == -1:
        return None                           # $-1 means nil
    data = await reader.readexactly(length)   # wait for all 8 bytes
    await reader.readexactly(2)               # and the \r\n after them
    return data
```

(Trimmed a little; the real one in `src/protocol.py` also checks the length is a number and handles the client hanging up halfway.)

The key word is **`await`** again. If only 3 of the 8 bytes have arrived, `readexactly(8)` just **pauses this client** until the rest show up. And from Part 1, we know what a pause means: the waiter goes and serves someone else.

### The drip-feed experiment 💧

I wanted proof of both halves of that: that the parser waits correctly, **and** that waiting doesn't block anyone else.

So I sent the 39-byte SET command **one byte at a time**, with a short sleep (about 20 ms) between each byte. 39 separate writes. Meanwhile, a second client sent `PING` over and over and timed each reply.

Results over **5 runs**:

- The SET came back as `OK` **every time** (5 of 5), after 0.63 to 0.67 seconds, which is just the time it took me to drip 39 bytes in.
- The other client got **39 to 41 PINGs answered per run**, and its slowest reply in any run was **2.3 ms**.

So while one client was sending a command at a snail's pace, the other one didn't notice at all.

> **Lesson:** never assume one read is one message. Parse what the protocol tells you to expect, and `await` until it's all there.

---

## Bug #1 from my notes: strings vs bytes 🧵

This is the first bug I wrote down while building MyRedis, back in September. Here it is, straight from my notes file:

> **Error:** `AttributeError: 'str' object has no attribute 'decode'`
>
> **Root cause:** the parser returned strings for command names, but the command registry used bytes keys.

A quick bit of Python background. Python has two kinds of "text":

- **`str`**: human text, like `"SET"`. Letters, emoji, any language.
- **`bytes`**: raw bytes off the network, like `b"SET"`. Just numbers from 0 to 255.

They look almost the same when you print them, but **`"SET" == b"SET"` is `False`** in Python. They're different types. Turning bytes into a str is called **decoding**; you can only decode bytes, which is why calling `.decode()` on something that's already a `str` blows up.

My parser returns **`bytes` for bulk strings** (`$`) but **`str` for simple strings** (`+`), because simple strings are things like `OK` that a human reads. And my command lookup is a dictionary keyed by bytes:

```python
self._commands = {b"SET": self.string.do_set, b"GET": self.string.do_get, ...}
handler = self._commands.get(command_parts[0].upper())
```

If a command name ever arrives as a `str`, the lookup misses, and the "unknown command" error message then tries to `.decode()` it. Crash.

My notes say I fixed it in September. **While writing this post, I checked whether I really had.** I sent a command whose name was a simple string instead of a bulk string: `*1\r\n+PING\r\n`.

```
reply: b'-ERR Internal server error\r\n'
```

And calling the command handler directly with `["PING"]` gave... `AttributeError: 'str' object has no attribute 'decode'`. **The exact same error from my notes, still there.**

So I went digging in git. The fix *was* real: on 2 September I added a few lines to `execute()` that turned a `str` command name into bytes. On 3 September I split my one big `commands.py` into a `commands/` folder, and **those few lines didn't make it across.** No test sent a `str` command name, so nothing noticed. The bug I'd "fixed" had been back for three months.

### The real fix: check at the door 🚪

The server shouldn't have to wonder, deep inside the command code, whether it got a str or bytes. So I made the parser check **once, at the boundary**, where bytes come in from the outside world:

```python
async def read_request(self, reader):
    value = await self.parse_value(reader)
    if not isinstance(value, list):
        raise ValueError(f"Expected array, got {type(value).__name__}")
    # Commands are arrays of bulk strings, so every part must be bytes.
    for part in value:
        if not isinstance(part, bytes):
            raise ValueError(f"Expected bulk string in command, got {type(part).__name__}")
    return value
```

Now everything past this point can rely on one rule: **a command is a list of bytes.** If a client breaks that rule, it gets a clear protocol error instead of an internal crash.

> **Lesson:** pick one representation for data inside your program, and convert or reject at the edge. "My client always sends bytes" is not the same as "the server always receives bytes."

---

## Re-reading my own code: the server that lost its place 📖

This is the part that surprised me most.

First, a reminder of how the server reads. Commands arrive as **one long stream of bytes, with no gaps between them**. The server knows where a command ends only because the command said so up front: "3 items", "the next one is 4 bytes", and so on. When it finishes one command, it assumes **the very next byte is the start of the next command**.

Think of order tickets glued end to end into one long strip of paper. The cook can only tell where one ticket stops because the top of each one says how many lines it has.

So what happens when one of those length lines is broken? Here's what my server did, in `src/server.py`:

```python
except ValueError as e:
    writer.write(self.protocol.encode_response(ValueError(f"Protocol error: {e}")))
    await writer.drain()
    continue        # ...and try to read the next command
```

Send an error, then **carry on reading from wherever the parser stopped**. That sounded friendly when I wrote it.

### The harmless version: 7 errors for 7 bytes

I'd even written a test for it. It sends `HELLO\r\n`, which isn't valid RESP, and the comment says:

```python
# The server will send an error for each byte (since it reads one byte at a time).
# Consume all 7 error responses.
```

Here's why there were 7. The server reads `H`. That isn't one of the five RESP symbols, so: error. Then `continue`: "read the next command", starting at `E`. Error. Then `L`. Error. And so on, once for every byte.

My own test **expected one error per byte** and called it passing. 😅 I'd noticed the strange behaviour and written it down as correct instead of asking why. Seven errors is silly, but harmless. The real question is: **what if the leftover bytes happen to look like a real command?**

### The harmful version: when data looks like a command 🧪

Say I'm using MyRedis to keep notes while writing this post. One note is literally an example of RESP: the text of a `DEL victim` command.

```
*2\r\n$3\r\nDEL\r\n$6\r\nvictim        ← 23 bytes of text, stored under the key "note"
```

That's **just text**, like a recipe card that says "throw everything in the bin". Reading the card isn't the same as doing it. And with a correct length, MyRedis gets this right: it reads exactly 23 bytes as the value without looking inside. I checked: `GET note` gives back the 23 bytes, and a key called `victim` is untouched.

Now the experiment. I stored `SET victim "still here"`, then sent **exactly the same note bytes, with one thing broken**: the length `23` became `2x`. That's the kind of thing a buggy client or one corrupted byte could do. Here I typed it by hand.

![Same bytes, one wrong character. Top: what the client meant, one SET command: *3, $3 SET, $4 note, $23, then the value "*2 $3 DEL $6 victim". The server reads 23 bytes as the value without looking inside, so GET note returns the 23 bytes and GET victim returns "still here". Bottom: what arrived, the same bytes with the length "$2x" instead of "$23". Step 1: "2x" isn't a number, so the SET fails and the server replies with an error. Step 2: the old code reads the next command from where it stopped, which is the start of the value. Step 3: those bytes form a valid command, so the server runs DEL victim. The reply is an error, then ":1" for 1 key deleted, and GET victim returns nil](images/part2-lost-place.png)

Step by step, the old server:

1. Read `*3`, `$3 SET` and `$4 note`. All fine.
2. Read `$2x`. **"2x" isn't a number.** It sent back an error and gave up on the SET.
3. Hit `continue` and started reading "the next command". But its position in the stream was now **the start of the value**.
4. The value happens to be a perfectly valid command, `DEL victim`. So it ran it.

What came back:

```
-ERR Protocol error: Invalid bulk string length: b'2x'
:1
```

The error, and then `:1`, which means "1 key deleted". From a second connection, `GET victim` now returned `$-1` (nil). **The key was gone.**

**`DEL victim` was never a command. It was the value of `note`.** The server turned data into a command because, after the error, it *guessed* where the next command started, and guessed wrong. It's the cook who finds a smudged line on a ticket, skips it, and reads the rest of the ticket as a brand-new order.

To be fair to my server: this needed a broken length line **and** a value shaped exactly like a command. I built both on purpose. In real life that would take a buggy client plus unlucky data. Unlikely, but the cost is a server running a command nobody sent.

### The fix: one error, then hang up ☎️

Once one length line is broken, the server **can't know** where the next command starts, because the lengths were its only markers. So it shouldn't guess. Now it replies once and closes the connection, and the client starts again on a fresh connection with no leftover bytes:

```python
except ValueError as e:
    # After malformed RESP we no longer know where the next
    # command starts, so reply once and close the connection.
    writer.write(self.protocol.encode_response(ValueError(f"Protocol error: {e}")))
    await writer.drain()
    break
```

That's a one-word change, `continue` to `break`. A well-behaved client just reconnects. I replaced my "7 errors" test with ones that check for exactly one error and a closed connection, and added a test that sends the `DEL victim` trick and checks the key survives.

I ran the same three bad inputs again, before and after:

![Three bad inputs, before and after the fix, one run each. Plain text "PING\r\n", 6 bytes: before, 6 error replies, one per byte, connection left open; after, 1 error reply, then the server hangs up. A SET with a broken length "$2x" whose value holds the bytes of DEL victim: before, the key was deleted, with 1 error then ":1" from a DEL that was never sent, and GET victim returned nil; after, 1 error and hang up, GET victim returns "still here". A command sent as simple strings, "*1\r\n+PING\r\n": before, internal server error from AttributeError 'str' object has no attribute 'decode'; after, a clear protocol error "Expected bulk string in command, got str"](images/part2-results.png)

The full test suite went from **81 to 84 tests, all passing**. Against the old code, **4 of the new tests fail**, which is how I know they actually catch these bugs.

> **Lesson:** after a parse error in a stream, you can't "skip ahead" safely, because you don't know where ahead is. Report it and start over with a fresh connection.

> **Lesson:** a test that encodes weird behaviour as "expected" is worse than no test. It makes the bug look approved.

---

## Being honest 🙋

- **No "plain text" commands.** If you connect with a tool like telnet and type `PING`, MyRedis now replies with one protocol error and hangs up (before the fix, it replied 6 times). It only speaks the array-of-bulk-strings form.
- **No limit on lengths.** A client can claim `$999999999` and MyRedis will patiently wait for that many bytes, holding whatever arrives in memory. I haven't measured how bad that gets, and I haven't fixed it yet.
- **I haven't compared any of this with a real Redis server.** Everything in this post is measured against MyRedis on my laptop. Small samples, too: the drip-feed test is 5 runs, and the before/after table is one run per input.
- **A line of dead code.** The parser checks `if not first_byte:` after `readexactly(1)`, but `readexactly` never returns empty bytes; it raises `IncompleteReadError` instead. That's still handled correctly, because (I checked) `IncompleteReadError` is a kind of `EOFError`. But the check itself never runs.
- **There's a debug `print` in the encoder** that fires for every item of every array the server sends back. I'm leaving it in for now on purpose: in Part 10 I'll measure the benchmark with and without it.

## Where we are 🗺️

- ✅ the server understands RESP: simple strings, errors, integers, bulk strings and arrays
- ✅ commands that arrive in pieces are parsed correctly (5 of 5 drip-feed runs, 39 one-byte writes each)
- ✅ a slow client doesn't slow anyone else down (slowest PING reply 2.3 ms)
- ✅ fixed: a bad message no longer lets leftover bytes run as commands
- ✅ fixed for real this time: command names are always bytes, checked at the door
- ✅ 84 tests passing

Now my server understands *how* a command is written, but every command still has to be taught what it *means*. In **Part 3**, I go from a giant `if/elif` chain to a command registry, and find out what happens when you `INCR` something that isn't a number.

See you in Part 3! 👋

---

*🧭 Building MyRedis, the series:*
1. [I Built My Own Redis to See What Happens When You Type SET](https://medium.com/@bpoyeka1/i-built-my-own-redis-to-see-what-happens-when-you-type-set-d0a846e735b7)
2. **Teaching My Redis Clone to Read RESP, the Language Every Redis Client Speaks** ← you are here
3. [From if/elif to a Command Registry: How My Redis Clone Runs SET, GET and INCR](https://medium.com/@bpoyeka1/from-if-elif-to-a-command-registry-how-my-redis-clone-runs-set-get-and-incr-377e9ab7395a)
