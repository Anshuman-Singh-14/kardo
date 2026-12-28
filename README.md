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

You need Python 3.12, [Ollama](https://ollama.com/download) and a finished bolchaal model in it.

```powershell
uv venv --python 3.12 .venv
uv pip install -e .
.\kardo --dry     # only shows what it would do
.\kardo
```

**For clips and recording**, once in OBS: Tools, WebSocket Server Settings, turn on *Enable WebSocket
server*, OK. And Settings, Output, turn on *Replay Buffer*. A clip is as long as the length set there. kardo
reads the server's password from OBS's own settings file and uses it only on this PC.

## Talk to it

```powershell
.\kardo --voice          # add --dry to only see what it understood
```

Press `ctrl+alt+k`, even inside a game, wait for the beep and speak. It stops when you do. It asks about risky
things out loud, and only a clear "haan" or "yes" counts.

- The microphone is on only between the two beeps, and recordings are never saved. The words are, in `personal\logs`.
- It takes about 3 seconds after you stop, on the processor. Needs about 1 GB of RAM.
- Speech becomes text with [Whisper-Hindi2Hinglish-Apex](https://huggingface.co/Oriserve/Whisper-Hindi2Hinglish-Apex)
  by Oriserve (Apache 2.0). Get it once, a 1.6 GB download:

```powershell
uvx --python 3.12 --from ctranslate2 --with torch --with transformers ct2-transformers-converter --model Oriserve/Whisper-Hindi2Hinglish-Apex --revision f3214eed20b4e4d4144e739982d911f87b9cb223 --quantization int8 --copy_files tokenizer.json preprocessor_config.json --output_dir personal\speech
```

- [earshot](https://github.com/Anshuman-Singh-14/earshot) handles the microphone. There is no wake word yet.

## Good to know

- **It asks first** before shutdown, restart, sleep and closing apps. It never closes anything by force.
- **Fixed list of actions:** the model picks an action and copies words from your sentence. It never writes
  commands. An unknown action, or a detail you didn't say, does nothing.
- **Spotify** only shows the search, you press play. Starting a song there needs Spotify's own web service.
- **Timers, reminders and planned shutdowns** wait inside kardo, so keep its window open.
- **Your files are safe:** it never deletes or overwrites one. Images are copied to a new folder, and tidying
  only moves loose files into folders like Images and Documents.
- **Which files?** Select them in File Explorer and say `ye photos`, or say a folder or name:
  `downloads wali images`. At most 300 at once.
- **Undo** takes back the last file change, tidying, volume, brightness or planned shutdown, until you close
  kardo. New files go to the Recycle Bin.
- **Images:** HEIC photos and moving GIFs don't work.
- `/clip_save` or `/open_app app=obs ; buffer_start` does actions directly, without the model.
- The model runs on the CPU, so games keep the graphics card.
- Everything you type is saved in `personal\logs`, only on your PC. YouTube, Google and Spotify see what you
  search for there.

## Your own settings

Optional, in `personal\config.toml`:

```toml
key = "ctrl+alt+k"                # the shortcut for talking
mic = "microphone array"          # part of a microphone's name. Normally the one Windows uses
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
