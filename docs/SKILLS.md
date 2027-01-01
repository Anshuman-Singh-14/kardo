# Plan: skills

**Goal:** ask kardo for anything a script can do. If it knows how, it does it. If not, it offers to learn, and
remembers. Everything it has learned is in one folder.

Status: A, B and C are built. The writer has been tried with made-up answers only, not with the real Gemini yet. D is
a plan.

## What a skill is

A folder in `personal\skills\`. Git ignores `personal\`, so your skills stay private.

```
personal\skills\study-setup\
    skill.toml
    run.ps1
```

```toml
name = "study setup"
say = ["study setup laga", "padhai wali windows khol"]
about = "Snaps GATE prep and Daily practice side by side"
ask_first = false     # true if you leave it out
timeout = 120         # seconds
```

## Where it fits

kardo tries these in order and stops at the first one that fits:

1. Your corrections (`learned.json`)
2. **Skills (new)**
3. Questions about the PC
4. bolchaal
5. Gemini or a Google search

A skill is carried out by one new action, `run_skill`. So the yes/no question, `--dry`, the log and the rule about
guests work as they do for every other action.

## Steps

| Step | What you get | Uses AI? |
|---|---|---|
| **A1. Run skills** | Say a skill's phrase and its script runs. First skill: study setup | No |
| **A2. Manage them** | `skills dikhao` lists them. A broken skill is reported, and kardo still starts | No |
| **A3. A new name** | `aaj se tera naam saber hai` changes the wake word. Built in, because it needs the microphone | No |
| **B1. Write a skill** | "I can't do that yet. Should I make it?" It writes the script and explains it, you approve | Yes |
| **B2. Repair a skill** | If a skill fails, it reads the error and suggests a fix, which you approve again | Yes |
| **C. Start by itself** | `start` in `skill.toml`: at sign-in, at a time, or when an app opens | No |
| **D. Any wording** | bolchaal learns to pick skills, so phrases needn't match | Training |

**A is done when** typing or saying `study setup laga` snaps both windows, `study setup mat laga` does nothing, and all
tests pass.

## Safety rules

1. **Nothing new runs without your yes.** You see what a script does, in plain words, and the script itself.
2. **Changed means new.** If an approved script's file changes, kardo asks again before running it.
3. **Your words never become code.** A skill is started by name. What you said isn't pasted into the script.
4. **Only you.** Other people's voices can't run or make skills, even harmless ones.
5. **Ask by default.** A skill asks before it runs unless its file says it is harmless.
6. **Phrases match closely.** Spelling may differ a little, but an extra word like `mat` means no match.
7. **Only approved files start by themselves.** Nobody may be there to answer, so a changed skill waits.
8. **No administrator rights, and a time limit.** A script that hangs is stopped.
9. **AI-written scripts** may move files to the Recycle Bin, but never delete them for good, touch passwords, pay for
   things or send messages.

Rule 9 is an instruction to the AI plus your own check, not a wall. A script runs with your account's rights, so
reading it before you say yes is the real protection.

## Cost

**A, C: nothing.** They are offline.

**B:** you pay only when a skill is written or repaired. Running it later is free. Rough guess for one script: 5,000
tokens in and 5,000 out, and up to three tries.

| Model | Price per million tokens, in / out | One skill, 1 to 3 tries |
|---|---|---|
| Gemini 3.8 Flash, free plan | free | $0 |
| Gemini 3.8 Flash, paid | $1.50 / $7.50 | $0.05 to $0.14 |
| Claude Sonnet 5.6 | $2 / $10 | $0.06 to $0.18 |
| Claude Opus 5.6 | $4 / $20 | $0.12 to $0.36 |

- Prices were looked up on 1 January 2027.
- A Google AI Plus plan is for Google's own apps. kardo uses the Gemini API, which has its own free plan and billing.
- kardo already connects to Gemini, so B can start there for free. Small models make more mistakes in scripts, so
  compare both on the same five requests before choosing.
- On Gemini's free plan, Google may use what you send. Send only the request and the rules, never file contents.
- bolchaal can't do this. It is trained to pick actions, and is too small to write scripts reliably.

## What it won't do

- Click around inside apps. Possible later, but slow, and it breaks when an app changes.
- Type passwords, pay, or run anything as administrator.
- Undo a skill. `undo` covers kardo's own actions only.

## Details that A takes care of

- `learn.py` saves commands that worked as training examples for bolchaal. bolchaal has no `run_skill` action, so skills
  must be left out there, or its next training could break.
- `windows.powershell()` is only for kardo's own fixed scripts. Skills get their own runner, with a time limit.
- Tests must never start real PowerShell.
- The log keeps what a script wrote, its exit code and its time. B2 needs that to repair a skill.

## Decided for B (1 January 2027)

- **Only scripts** for now, no clicking around in apps.
- **Gemini's free plan writes them.** If it isn't good enough, a paid API, with a limit of 200 rupees a month that kardo
  can't go past.
- **Files** go to the Recycle Bin only. Emptying it is a separate command that always asks.
- **The internet** only if you allow it for that skill.
- **Installing and changing settings** need two confirmations.
- **Off limits:** you choose the files and folders in the app. kardo's own actions stay out. A script isn't held back by
  the list. It gets the list when it runs, Gemini tells it to skip those places, and a script that names one of them gets
  a warning. The list itself isn't sent to Google.
- **It offers to learn** each time it can't do something, and says what the skill will do first. If a request is
  unclear, it asks, two questions at most.
- **You approve by clicking**, or with the super word. If a skill breaks, it offers a fix and you approve that too.
- **Mail:** kardo opens Gmail, and you use the Gemini in it. kardo doesn't read mail.

**The super word** is a secret word that replaces a click with your voice:

- It is a recording, not text. What you say has to sound like your own recordings of it, and be in your voice.
- kardo reads out what it will do, and then you say the word twice. So one mistake is never a yes.
- Only after a hands-free command in the owner's voice, and for one question.
- The logs say "super word used", never the word itself.
- It replaces every click, also for installs, settings and scripts with a warning, so that the PC can be used from across
  the room. Saying it twice is the double confirmation for those. kardo says the warning out loud first.
