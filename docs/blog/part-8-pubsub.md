# Pub/Sub in My Redis Clone: the Bug That Wasn't in the Server, and the Two That Were

![Cover: "Pub/Sub in my Redis clone: the bug that wasn't in the server, and the two that were", with the subtitle "A client that hung up, a server that stopped listening, and 100 subscribers who never left". A card on the right shows a subscriber that sends commands after SUBSCRIBE news. Before: PING, SUBSCRIBE sports and UNSUBSCRIBE news got no reply within 2 seconds, and a message published to news after UNSUBSCRIBE was still delivered. After: PONG, subscribed to sports, unsubscribed from news, and the later message was not delivered](images/part8-cover.png)

### Part 8 of "Building MyRedis": a client that hung up, a server that stopped listening, and 100 subscribers who never left

---

Up to now, every conversation with MyRedis has had the same shape. The client asks a question, the server answers, done. `GET name` → `"Bhargavi"`. One question, one answer.

**Pub/Sub** breaks that shape. A client says "tell me whenever anything happens on the `news` channel", and then it just **listens**. Answers arrive whenever someone else has something to say, for as long as the connection stays open.

When I built this in September, it didn't work: messages were published, and the subscriber never saw them. I spent a long time convinced the server was broken. It wasn't. The bug was in my **client**.

That's the story my notes tell. But this series is about re-reading my own code, and when I re-read the server, I found two bugs that **were** in the server: once a client subscribed, the server **stopped listening to it**, and clients who left were **never let go**.

---

## Pub/Sub in one minute 📻

Think of a **radio station**. The station broadcasts on a frequency. Anyone with a radio tuned to it hears the broadcast. The station doesn't know who's listening, and if nobody's tuned in, the broadcast just goes nowhere. Nothing is recorded.

Pub/Sub ("publish/subscribe") is the same:

- `SUBSCRIBE news` tunes a connection to the `news` channel
- `PUBLISH news "hello"` broadcasts `hello` to everyone tuned in, and replies with **how many** received it
- if nobody's subscribed, the message is simply dropped

In MyRedis, `PubSub` keeps a dictionary from each channel name to its list of subscribers. Each subscriber has its own `asyncio.Queue`, a **mailbox**. `PUBLISH` drops a copy of the message into every mailbox on that channel. Something else then has to take messages out of each mailbox and send them down the subscriber's connection. That "something else" is where both server bugs live.

## The bug that wasn't in the server 🕵️‍♀️

This one is from my notes. The broken client and the fix landed in the same commit as Pub/Sub itself, so the broken version isn't in git. I recreated it against the old server, and it looks like this:

```
subscriber:  SUBSCRIBE news         →  [b'subscribe', b'news', 1]
publisher:   PUBLISH news hello0    →  1
subscriber:  (nothing)
```

`PUBLISH` said **1 subscriber received it**. Terminal 1 showed nothing. So I was sure the problem was in the server: maybe the subscriber wasn't registered, or the publisher was looking at a different `PubSub` object, or the message never reached the mailbox.

So I added `print`s at **every step** of a message's journey:

```
PUBLISH command → CommandHandler → PubSub.publish() → subscriber's mailbox
               → subscriber's connection → writer.write()
```

And the prints said **every step worked**:

```
[PUBLISH] subscribers=1
[PUBLISH] subscriber ... active=True
[PUBLISH] after enqueue queue_size=1
Got message: ...
Message sent successfully
```

The server had found the subscriber, put the message in its mailbox, taken it out again, and written it to the socket. **The server was done.** So the problem had to be after the socket: in my client.

And there it was. My client, `src/client.py`, was written for the normal shape of conversation:

```python
writer.write(encoded)
response = await protocol.parse_value(reader)   # read ONE reply
print(f"Response: {response}")
writer.close()                                  # and hang up
```

Send, read one reply, **hang up**. Perfect for `GET`. But for `SUBSCRIBE`, the one reply is just "you're subscribed". The actual messages come later, and by then the client had already left.

It's like tuning in a radio, hearing the station announce its name, and switching it off.

The fix was to keep a subscriber's connection open and keep reading:

```python
if command[0].upper() == b"SUBSCRIBE":
    print(f"Response: {await protocol.parse_value(reader)}")
    while True:                                   # keep listening
        print(f"Message: {await protocol.parse_value(reader)}")
```

After that:

```
Response: [b'subscribe', b'news', 1]
Subscribed. Waiting for messages...
Message: [b'message', b'news', b'hello0']
Message: [b'message', b'news', b'hello1']
```

> **Lesson:** trace the data through **every** layer before blaming one. I suspected the most complicated part (the server), and the bug was in the simplest one (my own little test client).

### But why did PUBLISH say 1? 🤔

Re-reading this story, one thing still bothered me. If the client had hung up, why did `PUBLISH` say **1** received it?

So I ran my recreation again (subscribe, read one reply, hang up) and published three times:

```
PUBLISH news hello0  →  1
PUBLISH news hello1  →  1
PUBLISH news hello2  →  0
```

**The server didn't notice the client had left.** It kept counting it as a listener until a write to its connection actually failed, and that took two messages. So `PUBLISH` was reporting something that wasn't true, and that's exactly what convinced me the server was "working, but not delivering".

That made me read the server side properly.

---

## Re-reading my own code: the server that stopped listening 🙉

Here's the heart of the old connection loop in `server.py`, trimmed:

```python
while True:
    if subscribed:
        msg = await asyncio.wait_for(subscriber.queue.get(), timeout=0.5)
        writer.write(msg)
        await writer.drain()
        continue                       # back to the top, still subscribed

    command_parts = await self.protocol.read_request(reader)
    ...
```

Once a client is subscribed, every pass through the loop takes the first branch and `continue`s. The line that **reads from the client**, `read_request`, is never reached again.

Back to the waiter from Part 1. You order "keep bringing me the news", and from then on the waiter stands at the kitchen hatch, carrying news to your table, and **never looks at your table again**. You can wave all you like.

I tested what that means. A client subscribes to `news`, then sends three more commands on the same connection:

```
SUBSCRIBE news       →  [subscribe, news, 1]
PING                 →  (nothing within 2 s)
SUBSCRIBE sports     →  (nothing within 2 s)
UNSUBSCRIBE news     →  (nothing within 2 s)
```

Then, from another client:

```
PUBLISH sports goal               →  0     (the SUBSCRIBE never happened)
PUBLISH news after-unsubscribe    →  1     (the UNSUBSCRIBE never happened)
```

And the subscriber **received the `news` message it had unsubscribed from**. Once subscribed, a client could never unsubscribe, never add a channel, and never even check the connection was alive.

### The second bug: subscribers who never leave 👻

There's a quieter consequence. If the server never reads from a subscriber, it never sees the "end of file" that tells it **the client has gone**. The loop did check `writer.is_closing()` every half-second, but as the test below shows, that stayed false when the **client** left.

So I connected **100 subscribers** to `news`, closed all 100, and waited 3 seconds without publishing anything:

```
still subscribed to news:      100
connection handlers running:   100
```

**All 100 were still there.** Each one a ghost: still in the channel's list, still counted by `PUBLISH`, and still running a loop that woke up every half-second to check a mailbox nobody would ever read. They only got cleaned up if someone published to that channel and the write failed.

### The fix: two jobs, two tasks 🔧

The real mistake was asking **one loop to do two jobs**: read commands from the client, *and* forward messages to it. Each job spends its time waiting on something different, so whichever one the loop is waiting on, the other is ignored.

In asyncio, two jobs that wait on different things should be **two tasks**. So now, when a connection subscribes, the server starts a small separate task that does nothing but forward messages:

```python
async def _forward_messages(self, subscriber, writer):
    while True:
        msg = await subscriber.queue.get()
        if msg is None:              # told to stop
            return
        writer.write(msg)
        await writer.drain()
```

And the connection's own loop goes straight back to **reading commands**, subscribed or not:

```python
subscriber, replies = await self.pubsub.subscribe(writer, channels, subscriber)
...
if forwarder is None:
    forwarder = asyncio.create_task(self._forward_messages(subscriber, writer))
continue                             # back to reading commands
```

In waiter terms: a **runner** now carries the news to your table, and the waiter goes back to watching for your hand.

![One loop with two jobs, or two tasks: what a subscribed connection does in MyRedis. Before, one loop: once subscribed, it waits up to 0.5 seconds for a message, writes it to the client, and goes back to the top, so the line that reads a command from the client is never reached again. PING, SUBSCRIBE and UNSUBSCRIBE go unanswered, and a client that leaves is never noticed. After, two tasks: the connection loop reads a command, runs it and replies, and on end of file unsubscribes and stops the forwarder; a separate forwarder task waits for a message and writes it to the client. Each task waits on one thing, so neither job blocks the other](images/part8-tasks.png)

Because the loop keeps reading, it also sees the end of file the moment a client leaves. Then it takes the subscriber off every channel and stops its forwarder. Two smaller changes came with it:

- A second `SUBSCRIBE` on the same connection now **reuses** the connection's mailbox. The old code made a new mailbox for every `SUBSCRIBE`; that never showed, because the second `SUBSCRIBE` was never read.
- The debug `print`s from my September hunt (three per `PUBLISH`, two more per subscriber, and two per delivered message) are gone.

The same tests, after the fix:

```
PING                 →  PONG
SUBSCRIBE sports     →  [subscribe, sports, 1]
UNSUBSCRIBE news     →  ['news']
PUBLISH sports goal               →  1     (delivered)
PUBLISH news after-unsubscribe    →  0     (not delivered)

old client, hang up after subscribing:   PUBLISH → 0, 0, 0
100 subscribers leave:                   0 still subscribed, 0 handlers running
```

![Pub/Sub, measured before and after the fix, one run each. A subscriber sends PING, SUBSCRIBE sports and UNSUBSCRIBE news on the same connection: before, no reply to any of them within 2 seconds; after, PONG, subscribed to sports, and unsubscribed from news. A message published to news after UNSUBSCRIBE: before, delivered anyway, and PUBLISH returned 1; after, not delivered, PUBLISH returned 0. A client that hangs up right after subscribing, then 3 PUBLISHes: before, the replies were 1, 1, 0, because the server counted the client until a write failed; after, 0, 0, 0. 100 subscribers connect and leave, with no PUBLISH, checked 3 seconds later: before, 100 still subscribed and 100 handlers still running; after, 0 and 0](images/part8-results.png)

I added two tests: one where a subscriber pings, adds a channel and unsubscribes on the same connection, and one where a subscriber leaves and must be gone without anyone publishing. Both fail on the old code and pass on the new. The suite is now **114 tests, all passing**.

> **Lesson:** if one loop has two things to wait for, it will only ever wait for one of them. Give each its own task.

---

## The subscriber who never reads 🐌

One more experiment, which I haven't fixed. What if a subscriber stays connected but **stops reading**? Maybe it's slow, or stuck.

I subscribed a client that never reads anything, then published 50,000 messages of 1 KB each, and looked inside the server's mailbox for that subscriber:

```
after 10,000 messages:   9,629 waiting in the server's queue
after 30,000 messages:  29,629 waiting
after 50,000 messages:  49,629 waiting
```

The first 371 fit into the network buffers. After that, **every message piles up in the server's memory**, because the mailbox has no limit. At about 1 KB each, that's roughly **50 MB** held for one client who isn't listening. Keep publishing, and it keeps growing.

The usual answer is a limit: if a subscriber falls too far behind, disconnect it. I haven't added one yet, so for now **one stuck subscriber can make MyRedis use as much memory as publishers send it**.

---

## Being honest 🙋

- **A stuck subscriber's mailbox grows without limit.** 49,629 of 50,000 messages (about 50 MB) were waiting after one run. Not fixed.
- **I haven't checked these replies against real Redis.** My `subscribe` confirmation ends with the number of subscribers on that **channel**, and `UNSUBSCRIBE` replies with a plain list of channel names. I haven't checked either against what real Redis sends, so I can't promise a real Redis client library would understand them.
- **A subscribed connection can still run any command.** I haven't checked what real Redis allows there, so I've left it open rather than guess.
- **The client's interactive mode** still can't do Pub/Sub well: after `SUBSCRIBE`, it's stuck listening and you can't type anything else. I've read that in the code, not fixed it.
- **Small samples.** Each Pub/Sub scenario is one run on one laptop; the stuck-subscriber test is one run of 50,000 messages. Nothing compared with real Redis.

## Where we are 🗺️

- ✅ `SUBSCRIBE`, `PUBLISH` and `UNSUBSCRIBE` work, with a client that stays connected to listen
- ✅ the September bug was in the client: it hung up after the first reply
- ✅ fixed: a subscribed client is still listened to, so `PING`, more `SUBSCRIBE`s and `UNSUBSCRIBE` work
- ✅ fixed: a subscriber that leaves is removed at once (100 of 100 ghosts → 0)
- ✅ fixed: `PUBLISH` no longer counts clients that have gone
- ✅ measured: a stuck subscriber piles up every message in memory (not fixed)
- ✅ 114 tests passing

Speaking of memory: MyRedis keeps everything in RAM, and RAM runs out. In **Part 9**, I give it a memory limit and an **LRU eviction** policy, then fill it past the limit to see which keys it throws away.

See you in Part 9! 👋

---

*🧭 Building MyRedis, the series:*
1. [I Built My Own Redis to See What Happens When You Type SET](https://medium.com/@bpoyeka1/i-built-my-own-redis-to-see-what-happens-when-you-type-set-d0a846e735b7)
2. [Teaching My Redis Clone to Read RESP, the Language Every Redis Client Speaks](https://medium.com/@bpoyeka1/teaching-my-redis-clone-to-read-resp-the-language-every-redis-client-speaks-1d9851d1ae79)
3. [From if/elif to a Command Registry: How My Redis Clone Runs SET, GET and INCR](https://medium.com/@bpoyeka1/from-if-elif-to-a-command-registry-how-my-redis-clone-runs-set-get-and-incr-377e9ab7395a)
4. [How My Redis Clone Forgets: Expiring Keys Lazily and in the Background](https://medium.com/@bpoyeka1/how-my-redis-clone-forgets-expiring-keys-lazily-and-in-the-background-d6c0cc76a461)
5. [Adding Lists and Sets to My Redis Clone, and the Queue That Slowed Down as It Grew](https://medium.com/@bpoyeka1/adding-lists-and-sets-to-my-redis-clone-and-the-queue-that-slowed-down-as-it-grew-a993aa843ec3)
6. [Surviving a Restart: How My Redis Clone Saves Every Write to an Append-Only File](https://medium.com/@bpoyeka1/surviving-a-restart-how-my-redis-clone-saves-every-write-to-an-append-only-file-34a62dd38a63)
7. [Rewriting the Append-Only File: How My Redis Clone Turned 6 MB of History into 42 Bytes](https://medium.com/@bpoyeka1/rewriting-the-append-only-file-how-my-redis-clone-turned-6-mb-of-history-into-42-bytes-a6fe36608194)
8. **Pub/Sub in My Redis Clone: the Bug That Wasn't in the Server, and the Two That Were** ← you are here
9. [When Memory Runs Out: How My Redis Clone Picks Which Keys to Forget](https://medium.com/@bpoyeka1/when-memory-runs-out-how-my-redis-clone-picks-which-keys-to-forget-4f8d7b4ae93d)
