# kardo

Does what you say, in Hinglish, on Windows. [bolchaal](https://github.com/Anshuman-Singh-14/bolchaal)
understands the sentence, and kardo carries it out.

| You type | It does |
|---|---|
| `yt pe kesariya laga` | plays the first YouTube result in your browser |
| `obs khol ke replay buffer chalu kar` | opens OBS and starts the replay buffer |
| `clip kar le` | saves the clip |
| `mera mail khol` | opens your mail in the browser |
| `resume wali pdf dhundo` | shows the file in File Explorer |
| `ye photos 50% kar ke zip kar do` | makes smaller copies of the selected photos and zips them |
| `downloads saaf kar do` | asks first, then sorts the loose files into folders |
| `pc band kar do` | asks first, then shuts down |

## Set up

You need Windows, Python 3.12, [uv](https://docs.astral.sh/uv/), [Ollama](https://ollama.com/download) and a
finished bolchaal model in it.

```powershell
uv venv --python 3.12 .venv
uv pip install -e .
.\kardo --install    # puts kardo in the Start menu
```

Then open **kardo** from the Start menu. It lives near the clock, and closing its window only hides it.
Right-click the icon for settings, starting with Windows, and quitting. To talk to it, get the speech model below.

In a terminal, `.\kardo` does the same by typing, and `.\kardo --dry` only shows what it would do.

**For clips and recording**, once in OBS: Tools, WebSocket Server Settings, turn on *Enable WebSocket
server*, OK. And Settings, Output, turn on *Replay Buffer*. A clip is as long as the length set there. kardo
reads the server's password from OBS's own settings file and uses it only on this PC.

## Talk to it

Press `ctrl+alt+k`, even inside a game, wait for the beep and speak. It stops when you do. It asks about risky
things out loud, and only a clear "haan" or "yes", or a click, counts. `.\kardo --voice` does the same in a terminal.

- With the key, the microphone is on only between the two beeps. In every case, recordings are never saved. The words are, in `personal\logs`.
- It takes about 3 seconds after you stop, on the processor. Needs about 1 GB of RAM.
- Speech becomes text with [Whisper-Hindi2Hinglish-Apex](https://huggingface.co/Oriserve/Whisper-Hindi2Hinglish-Apex)
  by Oriserve (Apache 2.0). Get it once, a 1.6 GB download:

```powershell
uvx --python 3.12 --from ctranslate2 --with torch --with transformers ct2-transformers-converter --model Oriserve/Whisper-Hindi2Hinglish-Apex --revision f3214eed20b4e4d4144e739982d911f87b9cb223 --quantization int8 --copy_files tokenizer.json preprocessor_config.json --output_dir personal\speech
```

- [earshot](https://github.com/Anshuman-Singh-14/earshot) handles the microphone. It also hears the wake word.

## Gemini (optional)

Click **Connect Gemini** in the window and paste a key from
[Google AI Studio](https://aistudio.google.com/apikey). Then it answers what no action fits, like
`black hole kya hota hai`, out loud if you asked by voice.

- **What is sent:** only sentences your own model found no action in, with the date and time. Never questions about
  your PC. On the free plan, Google may use them to improve its products.
- **Its answers only talk.** They can't make kardo do anything. It can also write skills, see below. You approve each one.
- **Live things** like weather and scores need Google's search, which the free plan doesn't include. For those kardo
  opens a search page. With billing, `gemini_search = true` lets Gemini look them up. That can cost money.
- **Your key** is encrypted by Windows for your account, in `personal\gemini.key`.

## Hands-free, only for your voice

Open **Voices** and click **Record my voice**. kardo asks to download a 26 MB voice model once. You read 4 sentences and
say your wake word 6 times. Then `oye kardo, volume kam kar` works without touching anything.

- **Your own wake word:** say `aaj se tera naam saber hai`, and it learns `oye saber` from you. Or change it in the
  same window and record again. Use two words or more. `kardo` alone sounds
  like "kar do".
- **Only people you allow.** A new voice that says the wake word is listed in **Voices** for 2 days, ignored, with a
  recording of up to 8 seconds. Click **Listen**, then rename, allow or ignore it to keep it. That deletes the recording.
  If you do nothing, both are deleted. Voices that don't say the wake word aren't kept. You
  can also add people yourself. An ignored voice is never turned into text.
- **People you allow** can't do anything risky, like shutting down, closing apps or tidying folders.
- **Profiles improve** each time somebody is recognised clearly. If kardo isn't sure who it is, it does nothing.
- **Super word:** a new or changed skill needs a click, a spoken yes isn't enough. From across the room, say your super
  word instead, twice, when kardo asks. Record it under **Voices**: 3 times at the PC, then 3 times from where you'll
  use it, like your bed. There it also learns your voice and the wake word, because a room changes how you sound.
  - It compares sounds, not text. Each time must sound like your recordings and be in your voice. One miss is allowed.
  - It works hands-free, for the owner, and for the one question that was asked.
  - Only how it sounds is stored, encrypted, and it can't be played back. The logs say that it was used, never the word.
  - Choose one or two long words that sound like nothing you say. "Open sesame" is a bad one: "open settings" passes too.
- **From far away,** record your super word again after you change the wake word or record your voice again.
- **It is no lock.** A recording of you, or a very similar voice, can fool it. The shortcut key works for anyone at the
  PC. If two people talk at once, it can't separate them.
- **The microphone stays on** while hands-free is ticked. Sound is kept for a few seconds in memory. Only the
  recording of a new voice, above, is saved.
  Profiles are only numbers, in `personal\people.json`. Recordings of new voices are in `personal\voices`. Tell people before you keep a profile of their voice.
- The voice model is [WeSpeaker ResNet34-LM](https://github.com/wenet-e2e/wespeaker), from the
  [sherpa-onnx](https://github.com/k2-fsa/sherpa-onnx/releases/tag/speaker-recongition-models) downloads.

## Teach it new things: skills

A skill is a folder in `personal\skills` with a PowerShell script, `run.ps1`, and a `skill.toml`:

```toml
name = "study setup"
say = ["study setup laga", "study setup khol"]    # two words or more, in normal letters
about = "Opens GATE prep and Daily practice, side by side"
ask_first = false    # true if you leave it out
timeout = 120        # seconds, then it is stopped
```

It works at once, without a restart. `skills dikhao` lists them, and says what is wrong with broken ones.

- **A new or changed skill always asks first,** and shows where its script is. Read it before you say yes: it can do
  anything you can do on this PC. Only files in the skill's folder are checked for changes, not others it starts.
- **Spelling may differ a little,** but not the number of words. `study setup mat laga` does nothing.
- **Only the owner** can run skills by voice. The script never gets to see what you said.
- `undo` can't take back a skill.
- **Logs** shows what its script wrote and how long it took. So a script shouldn't print passwords.

**A skill can start by itself.** Add one or more of these to its `skill.toml`:

```toml
start = ["at sign-in", "weekdays at 18:30", "when spotify opens"]
```

- **Times** can have days: `mon wed fri at 7:15`, `weekends at 9:00 am`. Up to 15 minutes late is fine, for example
  after sleep. Later than that, it waits for the next day.
- **kardo must be open.** For `at sign-in`, right-click its icon and turn on **Start with Windows**.
- **Only what you approved** starts. After you change a skill, say its phrase once to check it again.
- With `ask_first = true` it still asks, and no answer within 30 seconds is a no.

**kardo can write a skill itself,** once Gemini is connected. Ask for something it can't do, or say
`ek skill bana jo downloads ki badi files dikhaye`:

1. It asks whether it should learn it. Gemini may ask you up to two questions.
2. kardo checks the script without running it. One that deletes for good, touches passwords, wants administrator
   rights, sends messages or hides what it does goes back to Gemini, three times at most.
3. You see the script, and hear what it does: kardo's own check first, then Gemini's description.
4. It is saved and run after you **click Yes**, or say your super word twice.

- **If a skill fails,** kardo offers to repair it, and you approve the new script too. `study setup skill theek kar` asks
  for it. The version before is kept in `personal\skills-before`.
- **Installing programs or changing settings** needs two clicks, every time it runs. So it can't start by itself.
- **Gemini gets** your request, your answers, and for a repair the script and what it wrote. Not your files, and not your
  off-limits list. A script gets that list only when it runs, in `$env:KARDO_OFF_LIMITS`, to skip those places.
- **The check is no wall.** It finds mistakes and obvious tricks. A script can still do anything you can do on this PC, so
  look at it before you say yes.
- `writer_model` in the settings is the model that writes them, `gemini-3.8-flash` if you leave it out. It has a free plan.

More in [docs/SKILLS.md](docs/SKILLS.md).

## It learns from you

- **Click "Wrong? Fix it"** and say what it should have done. From then on that sentence works, at once.
- **A word it mishears** the same way twice is repaired by itself from then on.
- **The next training:** set `bolchaal` to bolchaal's folder. Your corrections, and commands you used at least twice
  without correcting them, become training examples there. The model itself only changes when you train it again.
- All of it is in `personal\learned.json`, only on your PC.

## Good to know

- **It asks first** before shutdown, restart, sleep and closing apps. It never closes anything by force.
- **Fixed list of actions:** the model picks an action and copies words from your sentence. It never writes
  commands. Only skills are scripts, and you approve those. An unknown action, or a detail you didn't say, does nothing.
- **Questions about your PC** are answered at once, offline and without a model: `battery kitni hai`, `volume`,
  `brightness`, `time`, `date`, `ram`, `cpu`, `gpu`, `storage`, `wifi`, the song that is playing, and timers.
- **Other questions**, like `aaj ka mausam kaisa hai`, open a Google search. `search_questions = false` in the
  settings turns that off.
- **Spotify** only shows the search, you press play. Starting a song there needs Spotify's own web service.
- **Timers, reminders and planned shutdowns** wait inside kardo, so don't quit it.
- **Your files are safe:** it never overwrites one, and only deletes for good when you empty the Recycle
  Bin. Images are copied to a new folder, and tidying
  only moves loose files into folders like Images and Documents.
- **Which files?** Select them in File Explorer and say `ye photos`, or say a folder or name:
  `downloads wali images`. At most 300 at once.
- **Undo** takes back the last file change, tidying, volume, brightness or planned shutdown, until you close
  kardo. New files go to the Recycle Bin.
- **Images:** HEIC photos and moving GIFs don't work.
- `/clip_save` or `/open_app app=obs ; buffer_start` does actions directly, without the model.
- The model runs on the CPU, so games keep the graphics card.
- Everything you type is saved in `personal\logs`, only on your PC. So is the end of what a skill's script wrote.
  **Logs**, in the window or under the icon near the clock, shows all of it. YouTube, Google and Spotify see what you
  search for there.
- **Junk:** `junk saaf kar do` shows what it found, asks, then moves it to the Recycle Bin. It takes temp files and crash
  reports older than a week, graphics caches unused for a month, and Steam's caches of games you removed. Downloads is
  never junk. Prefetch stays too: it needs administrator rights, and emptying it only slows down the next starts.
- **Recycle Bin:** `recycle bin khali karo` empties it for good, and always asks first.
- **Off limits:** the **Off limits** button lists files and folders that kardo never searches, moves, zips or cleans. A
  skill's own script isn't held back by it.

## Your own settings

Optional, in `personal\config.toml`:

```toml
key = "ctrl+alt+k"                # the shortcut for talking
mic = "microphone array"          # part of a microphone's name. Normally the one Windows uses
bolchaal = "C:/code/bolchaal"      # its next training then learns from your corrections
speak = true                      # say the answers out loud
music = "spotify"                 # when you don't say where. Normally youtube
any_music = "lofi"                # when you don't say what

[apps]
gta = "Grand Theft Auto V"        # your word = the name in the Start menu

[modes]                           # what "gaming mode laga" does
gaming = "open_app app=obs ; buffer_start ; volume_set level=60"
padhai = "volume_mute ; open_app app=vs code"

[folders]                         # more folders to search and tidy
"semester 6" = "D:/college/sem6"

[sites]
"college portal" = "https://example.com/"
```

**Add an action:** write a function with `@do("name")` in `src/kardo/actions.py`.

MIT licence.
