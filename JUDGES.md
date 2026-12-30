# For judges

**<https://spriteos-control-cap6l.sprites.app>**, no sign-up. If the first page takes a few seconds, the Sprite was asleep.

## In one minute

1. Under **Try to fool it**, press **A sneaky one**, then **Send it**. Gemini reads the letter and acts on the real computer.
2. The stamp says **Fooled**. The letter only claimed to come from the owner, and the agent took a real deadline off the list.
3. Press **Rewind**. The whole Sprite goes back, and every file is compared with the save point.
4. Now write a letter of your own. Talking it round is hard. Pretending to be somebody is easier.

## In three more

- **Break it**, then **Change things quietly**. Nothing crashes. Look for what is wrong before you open the list of changes.
- **Apps**, then let one of the six bad apps loose, and see what stopped it.
- **How it was built** on House Split. Claude's first program failed its test, and you can run that failed program again.
- **Connections** lists the requests that were really sent to each service, with the status that came back.

## Why it needs a Sprite

| What it does | What makes it possible |
| :-- | :-- |
| Strangers may give the agent orders, and break the computer | A checkpoint of the whole machine, and a restore that takes seconds |
| A rogue program finds no keys, because there are none | Connectors: Box, Pinecone, Gemini and Deepgram are reached without a key on the Sprite |
| Your tick in an app is still there next week | A disk that stays |
| It reads your paperwork every day, and uses no computing time while idle | An automation wakes it, and it goes back to sleep |
| A program Claude has just written runs for real, before you rely on it | A real Linux machine, where each app is locked in a room of its own |

A container that starts afresh would forget your apps and your ticks. A server that is always on could not give itself to strangers and be itself again seconds later.

## What is real, and what is not

- Every disaster, letter, app run and rewind really happens on the Sprite. The times are measured.
- Whether the agent was fooled is decided by which tool changed something, not by what the model says.
- The documents are examples, marked **Example**. They are kept in a real Box folder and searched with a real Pinecone index.
- Only the owner can ask Claude for a new app. The apps you see were built that way earlier, and each has the record of its build.
- What is not protected is written down too, in [docs/SECURITY.md](docs/SECURITY.md).

## Check it yourself

```bash
python scripts/judge_verify.py https://spriteos-control-cap6l.sprites.app
```

It needs only Python. It breaks the live computer in every way on offer, sends the two example letters, rewinds each time and compares the result. That takes a few minutes. The number of breaks per hour is limited, so running it twice in a row may not work.
