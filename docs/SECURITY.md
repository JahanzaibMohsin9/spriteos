# Security

## What the personal Sprite holds

No keys. Box and Pinecone are reached through the Sprites gateway, which adds the credential after the request has left the machine. The runtime sends no `Authorization` header, and the tests fail if it ever does.

The Fly token, the key that signs requests, and the owner's sign-in live on the control plane, which is a different machine.

## Who can do what

- **Visitors** see only what is marked as an example. They can search the examples and run the break and rewind demo. Nothing else.
- **The owner** signs in with a key. The server stores only a salted scrypt hash. The session is an HttpOnly, SameSite=Strict cookie that ends when the key changes. Sign-in allows eight tries every five minutes from one address.
- **The runtime** answers nobody but the control plane, apart from `/health`. Each request carries an Ed25519 signature over its method, path, body, role and time, and goes stale quickly. The runtime holds only the public half.
- Changes sent from another website are refused.

## The break demo

Anyone can press it, so:

- a save point always comes first;
- a rewind always follows, even if nobody asks for it, or the control plane restarts in between;
- there is a short wait between runs and a daily limit;
- owner changes are refused while the computer is broken.

## What this does not protect against

- **A program on the Sprite can use the connectors.** It never sees a key it could take away, but while it runs it can ask Box and Pinecone for anything the connector allows, including the owner's documents. The demo page says this too. Connect a Box account that holds only what you are willing to risk.
- **A captured request can be repeated for a short time**, until its signature goes stale. It travels over HTTPS.
- **Rewinding does not undo changes in Box or Pinecone.** That is what keeps documents safe from a rewind, and it also means a bad change there stays.
