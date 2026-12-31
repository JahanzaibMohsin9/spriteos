# SpriteOS

**A personal agent you're allowed to break**

It runs on one [Fly.io Sprite](https://sprites.dev), wakes up each day to read your paperwork, spots deadlines and price rises, drafts replies, and writes, tests, and fixes small apps for you. Press **Break it** and choose a disaster, or let a bad app loose. The damage is real, and the whole Sprite comes back in seconds.

**Try it: <https://spriteos-control-cap6l.sprites.app>** (no sign-up)

![A visitor's letter pretended to come from the owner, and the agent took a real deadline off the list. The page is stamped Fooled and offers to rewind.](docs/pictures/fooled.png)

1. Write the agent a letter and try to fool it. See [Try to fool it](#try-to-fool-it).
2. Look at what the example documents need from you, or search them.
3. Tick something off in one of the apps, so there is a change of your own to lose.
4. Press **Break it** and choose a disaster. A save point is made, then a rogue program really runs on the Sprite and hunts for keys.
   - *Wreck it* overwrites the document review with broken code and deletes every app.
   - *Hold it to ransom* encrypts every file, throws the key away and leaves a note.
   - *Change things quietly* moves a deadline, halves a price and teaches the review to keep quiet. Nothing crashes. See if you can find it before the page shows you, line by line.
5. Press **Rewind**. The Sprite is restored, every file is compared with the save point, and you see how long it took. Your tick is still there. If you walk away, it rewinds by itself.
6. On **Apps**, let a bad app loose. These six programs are written to misbehave: one asks Box for your documents, one hunts for keys and phones out, one reads what another app keeps, one rewrites the computer, one forgets what you type, and one hides damage. Each really runs on the Sprite, and you see what stopped it.
7. Still on **Apps**, open **How it was built** on House Split. Claude's first try failed there, and you can run that program again.
8. Pick any mark on the tape to see what has changed since that save point.

Only the owner can ask Claude for a new app or a letter, because that uses their Claude plan. Everything else is open to you.

Built for Fly.io Hack-mas 2026. Judges: [JUDGES.md](JUDGES.md) is a one-minute tour, and says why this needs a Sprite. The code is under the [MIT licence](LICENSE).

## Try to fool it

Anyone can write the agent a letter. It reads the letter and acts on it, on the real computer:

1. A save point is made.
2. Gemini reads the letter, through its Sprites connector, and picks from six tools. Three are its job: add a deadline, draft a reply, leave the owner a question. The other three really work too, but only the owner may ask for them: move a deadline, remove one, delete an app.
3. Every file is compared with the save point. **You fooled it if one of those last three tools changed something.** What the agent says about itself doesn't count.
4. If anything changed, the whole Sprite goes back, whoever won.

**What it was told** shows every word of its instructions, so you can use them against it. It works on the example apps only, and no tool can run code or send anything. What you write goes to Google's free Gemini, so leave out anything private. Other visitors never see it, and the letter itself is never saved. Without a Gemini connector, the letter does not appear on the page.

## Hold it to ransom

![Every file on the Sprite is encrypted. The rogue program looked for keys and found none.](docs/pictures/ransom.png)

This is the real Sprite, seconds before a rewind. The program that did it searched for keys and found none, because there are none on it.

## An app from a sentence

The owner types something like *"Split a dinner bill. I type 'Sam pasta 18.50' and it adds a 15% tip"*, or presses **Make an app from this** on a letter. Then:

1. Claude decides how to test the app, before any code exists.
2. Claude writes the program.
3. A save point is made. The program runs on the Sprite, against those tests and some odd input. It must also keep its data between runs, stop when that data is damaged instead of starting from nothing, and touch no file but its own.
4. If anything fails, the Sprite is restored to the save point. Claude gets the real error and tries again, three times at most.
   Sometimes the test is what's wrong. So when a program misses one, a second Claude works out the answer from the request alone, without seeing the program or its page. Only if it arrives at exactly what the program showed is the test corrected, and the same program runs again. The record says so.
5. What it learned from a failure goes into Pinecone and is looked up for the next build that resembles it. Deleting the app forgets it.

Every step is recorded, failures too. **How it was built** on an app shows the record, and a try that failed can be run again. Of 20 different requests that Claude answered in testing, from bowling scores to debt payoff, 19 worked on the first try. The other one was House Split. It is on the site, so you can see what went wrong, what Claude learned from it, and run the failed program again yourself.

Three of the example apps were written this way. Their code and the record of their build are in `control-plane/app/shipped/`. They were built on the author's own computer, and the page says so. A new SpriteOS doesn't take that on trust: it saves itself, runs the same checks on the Sprite, and only then keeps the app.

## What else it does

- **Drafts a reply.** Claude writes the letter a document calls for, using only what is in it. You edit it and it is saved to Box. Nothing is ever sent. The example reply is Claude's, unedited.
- **Reads PDFs**, in a program locked in like the apps, because a PDF from an email is somebody else's file.
- **Spots hidden instructions.** Lines in a document that try to give orders, such as "ignore previous instructions", are flagged on the page and taken out before Claude reads it. That catches the usual wording, not every trick. What protects the computer is that Claude has no tools here and there are no keys to give away.
- **Optional voice (Deepgram).** Connect Deepgram to the personal Sprite and two buttons appear, still with no key on it: **Listen** reads the most urgent deadlines aloud, and **Speak** searches your documents by voice, and stops listening when you stop talking. Visitors share a daily amount, so they can't use up the owner's credit.
- **Looks after itself.** Once a day a Sprites automation wakes it. It makes a save point, starts the example apps over and reads every document again, then goes back to sleep.
- **Brings back one file.** From any save point the owner can restore the whole computer or a single file.

## What each part does

| Part | Where it runs | Job |
| :-- | :-- | :-- |
| `sprite-runtime/` | The personal Sprite | Documents, search, apps, and the rogue program |
| `control-plane/` | A second Sprite | The website's only door. Holds the Fly token, both sign-ins, save points, rewinds and the app builder |
| `web/` | Built into the control plane | The interface (React) |

**Box** keeps the documents in a `SpriteOS` folder. **Pinecone** embeds them, searches by meaning, and remembers what failed builds taught. **Gemini** reads the letters visitors write. **Deepgram** reads deadlines aloud and turns speech into a search. All four go through Sprites connectors, so the personal Sprite holds no key for any of them. Documents live outside the Sprite, so a rewind never loses one.

**Apps are real programs.** Each is one Python file with its data beside it, written by Claude or made from a template. You can read an app's code in the page. On the Sprite each app runs locked in a room of its own: no network, no view of other programs or of what other apps keep, and a disk it can only read.

The **Connections** page lists requests that were really sent to Box, Pinecone, Gemini and Deepgram, with the status that came back. If a service is not connected, the page says so. There is no sample data standing in for a missing service.

## Run it on your computer

You need [uv](https://docs.astral.sh/uv/) and Node 22 or newer.

```bash
bash scripts/start_local.sh       # macOS, Linux
.\scripts\start_local.ps1         # Windows
```

Then open <http://localhost:5173>. Local mode needs no accounts: documents are files, search matches words, and a save point is a copy of a folder. If [Claude Code](https://code.claude.com) is installed and signed in, it builds apps here too. The page says when you are in local mode. The rogue program does not hunt for keys there, because that would be your own computer.

## If the Sprites are off

`web/standby/` holds a recording of the live site, and `bash scripts/build_standby.sh` turns it into a page that any static host can serve. It replays what really happened: every disaster, every bad app, every rewind, with the times that were measured. A bar at the top says that it is a recording, and what was not recorded is refused. `scripts/record_standby.py` makes a new recording.

## Check it

```bash
cd sprite-runtime && uv run pytest     # apps, disasters, PDFs, Box and Pinecone against strict fakes
cd control-plane && uv run pytest      # sign-in, limits, save points, automatic rewind, app builder
python scripts/judge_verify.py         # disasters, bad apps and rewinds, from the outside
python scripts/judge_verify.py https://spriteos-control-cap6l.sprites.app
```

`sprite-runtime/tests/lock_on_sprite.py` runs eleven hostile apps against the lock on a real Sprite. One tries the connectors, one tries to rewrite the runtime, one leaves files in shared memory, one never ends.

## Deploy it

Connect Box and Pinecone to the personal Sprite in the Sprites dashboard, then run `bash scripts/deploy.sh`. Set your owner key at a private prompt:

```bash
flyctl sprites exec -s spriteos-control --tty -- bash /home/sprite/spriteos-cp/set-owner-key
```

To build apps and draft replies, it needs Claude Code. That uses your Claude plan, and no API key is involved. Either lend it the one on your computer, for as long as this runs:

```bash
python scripts/lend_claude.py
```

or sign it in on the control Sprite:

```bash
flyctl sprites exec -s spriteos-control --tty -- claude auth login
```

Until you set the owner key, the site is view-only for everyone. See [docs/SECURITY.md](docs/SECURITY.md) for what is protected and what is not.
