# I Built My Own Redis to See What Happens When You Type SET

![Cover: "I built my own Redis to see what happens when you type SET". A chart on the right shows 3 clients that each need 3 seconds of waiting: served one at a time they finish at 3, 6 and 9 seconds (all done in 9.01 s); served with async they all finish together (all done in 3.01 s)](images/part1-cover.png)

### Part 1 of "Building MyRedis": what Redis is, why I rebuilt it, and the 3-second experiment that finally made async click

---

I've used Redis for a while. You type this:

```
SET user:1 Bhargavi
GET user:1
```

and you get `"Bhargavi"` back. Fast. Every time.

But I couldn't have told you what actually happens between pressing Enter and seeing the answer. Where does the command go? How does the server know where one command ends and the next begins? What if a thousand programs ask at the same time? What happens to my data if the server restarts?

So I did the most direct thing I could think of: **I built my own Redis, from scratch, in Python.** I called it **MyRedis**.

It's not a replacement for the real thing. It's a way to learn what's underneath. This series walks through it one piece at a time, and explains every decision on the way. I'm re-learning each piece as I write about it, so if I find something I did wrong, you'll see me fix it.

---

## So what is Redis? 🗝️

Think of a Python dictionary:

```python
cache = {}
cache["user:1"] = "Bhargavi"
cache["user:1"]   # -> "Bhargavi"
```

Now imagine that dictionary lives on **another computer**, and lots of programs can read and write it **at the same time, over the network.** That's the core idea of Redis. (The name even stands for **RE**mote **DI**ctionary **S**erver.)

Two things make it special:

- 🏎️ **It keeps everything in memory (RAM)**, not on a disk. Reading from memory is far faster than reading from disk. That's why Redis is so often used as a **cache**: a fast copy of data you'd otherwise fetch from somewhere slow.
- 🧰 **The values aren't just strings.** It can store lists, sets and more, and do things like "delete this key after 60 seconds" or "send this message to everyone listening on a channel."

## Why build one? 🛠️

Because using a tool and understanding it are different things. To make even a tiny Redis work, I had to learn:

- how a program **listens for connections** over a network
- how to handle **many clients at once** without them waiting on each other
- how two programs **agree on a language** to talk in (a protocol)
- how to **keep data safe** when the server restarts
- what to do when memory **runs out**

I built it in phases, one small step at a time. This series follows the same order:

![The plan, one phase at a time: 1, a server that accepts connections (this post); 2, RESP, the language Redis clients speak; 3, real commands like SET, GET and INCR; 4, keys that expire; 5, lists and sets; 6 and 7, saving to disk and keeping that file small; 8, Pub/Sub, live messages between clients; 9, throwing out old keys when memory is full; 10, monitoring, Docker and benchmarks](images/part1-roadmap.png)

---

## Step 1: a server is a program that waits ☎️

A **server** is just a program that sits there and waits for someone to talk to it.

The "talking" happens over **TCP**, the same thing your browser uses to load websites. The easiest way to think about TCP is a **phone call**:

1. 📞 The client dials a number. That number is an **address + port**. Mine is `127.0.0.1:6380` (`127.0.0.1` means "this same computer"; real Redis uses port 6379, so I picked 6380 to let both run side by side).
2. 🤝 The server picks up. Now there's a **connection**.
3. 💬 Both sides can send **bytes** to each other, in order, until someone hangs up.

Here's the heart of my very first version (Phase 1). It's short:

```python
async def handle_client(reader, writer):
    data = await reader.read(1024)          # wait for the client to say something
    await asyncio.sleep(3)                  # pretend to do slow work
    writer.write(b"Hello from MyRedis!\r\n")
    await writer.drain()                    # make sure it actually gets sent
    writer.close()

server = await asyncio.start_server(handle_client, "127.0.0.1", 6380)
await server.serve_forever()
```

`start_server` does the "pick up the phone" part. Every time a client connects, it calls `handle_client` with two things: a **reader** (to listen) and a **writer** (to talk back).

That `asyncio.sleep(3)` looks odd. Why make the server deliberately slow? Because it's the whole point of this post. 👇

## The real problem: more than one caller 🍽️

One client is easy. But a cache is useful *because* many programs share it. What happens when three clients call at the same moment, and each needs something that takes a while?

Picture a restaurant with **one waiter**.

- 🐢 **Bad waiter:** takes table 1's order, walks to the kitchen, **stands there until the food is ready**, brings it out. Only then goes to table 2. Table 3 is furious.
- 🏃 **Good waiter:** takes table 1's order, hands it to the kitchen, and **while the food cooks**, takes table 2's order, then table 3's. Brings each plate out when it's ready.

Same single waiter. The difference is what they do **while waiting.**

In Python, the good waiter is **asyncio**, and the two magic words are `async` and `await`. I wrote these comments in my Phase 1 code to remind myself:

> `async` → *"This function can pause while it waits for something."*
>
> `await` → *"I need this result before I can continue, but while I'm waiting, let the event loop work on other tasks."*

The **event loop** is the waiter. Every `await` is the moment the waiter says "okay, the kitchen's got this" and goes to serve someone else.

## The experiment 🧪

I wanted to *see* the difference, not just believe it. So I took the Phase 1 server and ran it two ways:

1. **Async wait:** `await asyncio.sleep(3)`, exactly as I committed it.
2. **Blocking wait:** `time.sleep(3)`. Looks almost the same, but it's the bad waiter. It freezes the whole program for 3 seconds and doesn't let anyone else be served.

Then I connected **3 clients at the same moment** and timed how long each one waited for its reply.

![Measured timings for 3 clients connecting at once. Blocking wait with time.sleep(3): client 1 finishes at 3.00 s, client 2 at 6.00 s, client 3 at 9.00 s, because each waits in line. Async wait with await asyncio.sleep(3): all three clients finish at 3.01 s](images/part1-experiment.png)

- **Blocking:** 3.00 s, 6.00 s, 9.00 s. Each client waited in line behind the others. **All done in 9.01 s.**
- **Async:** 3.01 s, 3.01 s, 3.01 s. All three waited **together.** **All done in 3.01 s.**

Same server, same one thread, same 3 seconds of work per client. **Three times faster**, just by waiting the right way. With 100 clients, the blocking version would take about 5 minutes; the async one, still about 3 seconds.

> **Lesson:** async doesn't make any single job faster. Each client still waited 3 seconds. It makes the **waiting overlap.** And a server spends most of its life waiting: for the network, for the disk, for the next command.

This is also, roughly, how the real Redis works: it runs your commands on **one main thread** with an event loop, rather than one thread per client. One fast waiter, never standing idle by the kitchen.

## One trap: `await` only helps if you actually wait 🪤

The blocking version is a warning for the rest of the project. `time.sleep(3)` is obviously slow, but the same freeze happens with anything that **doesn't `await`**:

- writing to a file the normal way
- a long loop that crunches numbers
- calling a library that isn't async

While that code runs, **every other client is stuck**, just like clients 2 and 3 above. I'll hit exactly this problem in Phase 6, when I start saving data to disk. (Spoiler: my first version froze the server on every write.)

> **Lesson:** in an async server, one slow, non-awaiting line of code blocks **everyone**, not just the client who asked for it.

---

## Being honest 🙋

- **The Phase 1 server isn't Redis yet.** It reads one chunk of bytes, says hello, and hangs up. It doesn't understand a single command. That's Part 2.
- **The `sleep(3)` is fake work.** Real Redis commands take microseconds, not seconds. I used a big, obvious delay so the effect is easy to see. The principle is the same; the numbers in a real server are much smaller.
- **The experiment is small:** 3 clients, one run each, on my laptop. But the pattern (3 / 6 / 9 vs 3 / 3 / 3) is exactly what you'd predict, and you can run it yourself in a minute.

## Where we are 🗺️

- ✅ a TCP server that accepts connections on port 6380
- ✅ many clients at once, on a single thread, using `asyncio`
- ✅ measured: 3 clients finish in **3.01 s** with async vs **9.01 s** blocking
- ✅ a rule to remember: never block the event loop

Next up: my server can hear bytes, but it doesn't understand them. In **Part 2**, I teach it **RESP**, the surprisingly simple language every Redis client speaks, and fix my first real bug: mixing up text and bytes.

See you in Part 2! 👋

---

*🧭 Building MyRedis, the series:*
1. **I Built My Own Redis to See What Happens When You Type SET** ← you are here
2. [Teaching My Redis Clone to Read RESP, the Language Every Redis Client Speaks](https://medium.com/@bpoyeka1/teaching-my-redis-clone-to-read-resp-the-language-every-redis-client-speaks-1d9851d1ae79)
