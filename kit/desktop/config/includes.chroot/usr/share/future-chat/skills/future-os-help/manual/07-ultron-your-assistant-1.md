## 6. Ultron, your assistant

Ultron answers questions, explains errors and can help you use the PC. Its engine is **Goose**, an open-source AI assistant.

- **To talk:** click the Orb or press **Meta+Shift+Space**, and speak when the Orb turns green. See [Talking to Ultron](#talking-to-ultron).
- **To type:** press **Meta+Space**, type a question and press Enter. Esc hides the panel.
- **For longer work:** open [Ultron Chat](#ultron-chat-a-full-window-for-longer-work).
- **Offline AI:**
  - A small AI model runs on your PC, so Ultron works with no internet and no account.
  - It loads in the background a few minutes after you log in, or as soon as you ask your first question. Until it's ready, Ultron says "still loading". Try again shortly.
  - It needs 6 GB of memory or more. On smaller PCs it's off by default. To use it anyway, open **Control Centre > Overview > Assistant** and choose **On**. Ultron then uses a lighter model that's quicker but gives shorter answers.
  - Choose **Off** there to never use the offline AI, for example when you use an online AI.
- **What Ultron can do depends on your PC's memory:**

  | Memory | What Ultron can do |
  |---|---|
  | 8 GB or more | Full access: it can run commands and edit files when you ask, and use the screen through Future Pilot |
  | 6 to 8 GB | It can use the screen through Future Pilot, which asks before every click. It can't run commands or change files. |
  | Under 6 GB, with Assistant set to On | Chat only |

  With full access, Ultron acts without asking first from the Orb. In Ultron Chat it always asks. If something goes wrong, you can undo system changes with a snapshot ([section 14](#14-snapshots-and-backup)).
- **Stronger offline AI (8 GB or more):**
  - In **Control Centre > Overview > Assistant**, click **Download it** to get a stronger offline AI. It gives better answers and is better at doing tasks for you.
  - It's a one-time download: about 2.5 GB on 8 GB PCs, and about 5.2 GB on PCs with 12 GB or more.
  - Ultron uses it from your next log-in. **Remove it** goes back to the standard model and frees the space.
- **Smarter answers with an online AI:**
  1. Right-click the Orb and choose **Open Ultron in a terminal**.
  2. Type `exit`.
  3. Run `goose configure` and choose your AI service. Your questions then go to that service.

  From then on FutureOS New Dawn leaves Ultron's settings to you.
- **Longer conversations:** **Open Ultron in a terminal** shows the full conversation, with every step Ultron takes.

### Talking to Ultron
1. Click the Orb once, press **Talk** in the panel, or press **Meta+Shift+Space**.
2. When the Orb turns green, say what you want. Stop speaking and Ultron takes it from there.
3. Ultron answers out loud, then listens again, so you can carry on without touching anything.

- **To cut in** while Ultron is speaking, click the Orb. It stops and listens.
- **To finish**, say "goodbye" or "that's all", click the Orb while it's green, or press Esc. If you say nothing for about 10 seconds, it stops listening by itself.
- **Done at once, without the AI:** "turn it up", "set the volume to 30 percent", "mute", "open the browser", "what time is it?", "lock the screen" and music requests such as "next song". These work even when the offline AI is off, and when you type them too.
- **On a slower PC** the AI can take a few minutes to answer. Ultron says "Let me think", then starts speaking as soon as the first sentence is ready.
- **Privacy:** the microphone is on only while the Orb is green. Your voice is turned into words on this PC, and is never saved or sent anywhere. If you set up an online AI, the words (not your voice) go to that service, as they do when you type.
- **On PCs with full access** (8 GB or more), Ultron is told to say what it's about to do and wait for your "yes" before it runs a command or changes a file, because words can be misheard.
- **To change the voice or turn talking off**, open **Control Centre > Overview > Assistant**. Talking uses about 450 MB of memory, and gives it all back when you finish.
- Ultron understands and speaks English only for now.
