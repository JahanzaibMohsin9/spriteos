# Security

## What the personal Sprite holds

No keys. Box, Pinecone, Gemini and Deepgram are reached through the Sprites gateway, which adds the credential after the request has left the machine. The runtime sends no `Authorization` header, and the tests fail if it ever does.

The Fly token, the key that signs requests, and the owner's sign-in live on the control plane, which is a different machine.

## Who can do what

- **Visitors** see only what is marked as an example. They can search the examples, tick things off in the example apps, see what changed since a save point, run the break and rewind demo, and run a failed try of a public build or one of the five bad apps in `control-plane/app/misfits.py`. They cannot send a program of their own. Nothing else. Of files that are not examples they learn only how many changed, never their names. The list of requests to Box hides which file each one was about.
- **The owner** signs in with a key. The server stores only a salted scrypt hash. The session is an HttpOnly, SameSite=Strict cookie that ends when the key changes. Sign-in allows eight tries every five minutes from one address.
- **The runtime** answers nobody but the control plane, apart from `/health`. Each request carries an Ed25519 signature over its method, path, body, role and time, and goes stale quickly. The runtime holds only the public half.
- Changes sent from another website are refused.

## Programs written by Claude

Nobody has read such a program before it runs, so it is treated as hostile.

- **Claude can only answer in text.** Every tool is switched off. Its sign-in is on the control plane, and the personal Sprite never sees it.
- **Each app runs locked in on the Sprite**, in its own network, process, mount and shared-memory namespaces without any privileges. It cannot reach Box, Pinecone, the internet, the Sprite's control socket or the system's own services. It cannot see other programs, or leave anything behind in shared memory or a temporary folder.
- **Each app has a room of its own**: an empty folder with a copy of its program and its data, and the home folder is hidden from it. The rest of the disk is read-only. Afterwards only its own data file is taken back, at most 2 MB. So an app cannot read or change what another app keeps.
- **A save point comes before each try**, and a failed try is undone by restoring the Sprite.
- **What an app prints is checked against a strict shape** and shown as plain text.
- **A PDF is read the same way**, by a locked-in program with limited memory, because it is somebody else's file.
- **An app made from a private document is private.** Visitors see neither the app nor its record, nor a lesson learned from it.

**Claude can be lent instead of signed in on a server.** `scripts/lend_claude.py` runs on the owner's computer, fetches questions through `flyctl` and sends back answers. It refuses any question that would switch a tool on, and runs Claude in an empty folder. The sign-in never leaves that computer. Fetching a question takes the owner's Fly account, and answering one cannot start a build.

In local mode there is no such lock. An app then runs as an ordinary program with your own rights, so read its code if that worries you.

## The break demo

Anyone can press it, so:

- a save point always comes first;
- a rewind always follows, even if nobody asks for it, or the control plane restarts in between;
- one runs at a time, for all visitors together. There is a short wait between runs, a limit per address and a daily limit, and only runs that really happen count;
- owner changes are refused while the computer is broken.

## Letters from visitors

A letter may try anything, so nothing depends on the agent behaving well:

- it has six tools and no others. None runs code, opens an address or sends anything;
- they reach the example apps only. What is private is never shown to the model;
- a save point comes first. If a file changed, or the agent stopped halfway, the whole Sprite is rewound;
- whether it was fooled is decided by which tool changed something, not by what the model says;
- the letter goes to Google through the Gemini connector. On Gemini's free tier Google may use it to improve its products, so the page asks people to leave out anything private;
- only whoever wrote a letter can follow it, with a long random number their page made up. Others see that a letter is being read, and a deadline it added reads "From a visitor's letter". The control plane keeps the last 50 in memory and none on disk;
- the limits on the break demo count for letters too.

## Copies on the control plane

A save point holds the whole Sprite, but nothing can look inside one without restoring it. To show what changed, the control plane keeps the text of the home folder at each of the last 60 save points, and at the owner's own ones for longer. That includes the owner's app data. It is on the same machine as the Fly token and is only ever shown to the owner. Documents are not in it.

## What this does not protect against

- **An app can read the runtime's own code** and the Python that runs it. Both are public, and there is no key among them.
- **What you ask for goes to Claude**, along with the document you chose or the app you are changing. No other document is sent.
- **The rogue program can use the connectors.** It is not locked in, because its job is to show the worst case. It never sees a key it could take away, but while it runs it can ask Box, Pinecone, Gemini and Deepgram for anything their connectors allow, including the owner's documents, and use up the credit on those accounts. That goes for every connector this Sprite may use, also ones SpriteOS has no use for, and its report lists them all. The demo page says this too. So give the Sprite only the connectors SpriteOS uses (Box and Pinecone, plus Gemini and Deepgram if you want letters and voice), and a Box account that holds only what you are willing to risk.
- **A captured request can be repeated for a short time**, until its signature goes stale. It travels over HTTPS.
- **Rewinding does not undo changes in Box or Pinecone.** That is what keeps documents safe from a rewind, and it also means a bad change there stays.
