---
name: simlibas-studio
description: All-in-one assistant editor for raw video - vlogs, documentaries, events, interviews. Picks the good clips and their best moments (focus, shake, exposure, voices), never cuts a sentence, describes every shot and builds a rough cut of any length for Premiere, DaVinci Resolve, Final Cut or CapCut, with B-roll laid over interviews on a second track. Cuts the interviewer's questions, filler sounds (eee, um) and long pauses from talking clips, cleans noisy speech, stabilises handheld shots, converts log footage (F-Log), matches colour, adds 15 looks or a reference-photo match (exportable .cube LUTs), transcribes speech and writes subtitles in any language. Runs locally; downloads model files once, after asking. Use when someone has raw footage to sort, cut or polish. Triggers - log my footage, selects, rough cut, timeline, remove ums, stabilise, F-Log, LUT, colour grade, subtitles, clean audio, ham görüntü, kaba kurgu, eee kes, duraksama, titreme, renk, LOG, altyazı, gürültü temizle.
---

# Simlibas Studio

Turns a folder of raw clips into an editor-ready log: what is in each clip, which parts are usable,
which shots are the best, and a suggested order for the rough cut. Built for footage that a transcript
can't describe: walking shots, markets, landscapes, details, people at work.
Answer the user in their language (Turkish or English); write the log in that language too.

| Script | Does |
|---|---|
| `scripts/scan.py` | probes every clip, samples it at 8 fps, measures sharpness, shake, exposure, camera move, scene cuts and sound, finds usable segments, makes one contact sheet per clip |
| `scripts/report.py` | merges the scan with your notes into `footage_log.md`, `footage_log.csv` and, with `--reel`, `selects_reel.mp4`; moves every in/out point so it never lands inside a sentence or a sudden camera move |
| `scripts/clean_audio.py` | cleans the sound of clips with voices (wind rumble, hiss, engines, crowd) and levels it (-16 LUFS); the picture is copied untouched |
| `scripts/subtitles.py` | transcribes the clips with voices locally (Whisper, ~99 languages), writes `.srt` per clip and a searchable transcript |
| `scripts/translate_subs.py` | turns those subtitles into any other languages (Claude translates; timing is kept) |
| `scripts/grade.py` | matches colour and brightness across the shoot, then adds a look, a match to a reference photo or the user's `.cube`; renders a preview of every look |
| `scripts/looks.py` | the look library: 15 looks built as real 33-point `.cube` LUTs, exportable as a pack; F-Log / F-Log2 to Rec.709 conversion |
| `scripts/speakers.py` | tells the interviewer from the interviewee (loudness, pitch, questions) so the questions can be cut |
| `scripts/tighten.py` | cuts filler sounds, stutters and long pauses from talking clips; jump-cut timeline, retimed subtitles, rendered preview |
| `scripts/timeline.py` | the rough cut as `.fcpxml` (Final Cut, Resolve), Premiere XML, plus subtitles and the look on the timeline |
| `scripts/broll.py` | lays B-roll over the talking on a second picture track (V2), matched to what is said, and hides the jump cuts |
| `scripts/capcut.py` | writes the rough cut, B-roll track included, as a new editable CapCut project (experimental) |
| `scripts/render.py` | the rough cut as numbered clips for CapCut, an EDL, a music bed dipped under speech, chapter titles and a 720p preview |
| `scripts/reframe.py` | vertical 9:16 (or 4:5, 1:1) version that follows the person on screen, with subtitles placed for Reels/TikTok/Shorts |
| `scripts/doctor.py` | checks ffmpeg, Python packages and models, and says exactly how to install what is missing |

Needs `ffmpeg` (with libass and vid.stab, as in the usual builds), `ffprobe`, Python 3.10+ and the Python packages in
`requirements.txt` (fixed versions: `opencv-python-headless`, `numpy`, `onnxruntime`, and `faster-whisper` for subtitles).
**Model files are downloaded on first use, only after the user agrees**: Silero VAD (voices, MIT), RNNoise weights
(speech cleaning, BSD), YuNet (faces, MIT), about 2.7 MB together, and the Whisper speech model for subtitles
(base ≈ 150 MB, small ≈ 490 MB, medium ≈ 1.5 GB or large-v3 ≈ 3.1 GB, MIT), from GitHub and Hugging Face at fixed versions. Each file is checked against its
SHA-256 and is weights only: nothing downloaded is run or imported. They are kept in `~/.cache/simlibas-studio`
(or `$SIMLIBAS_STUDIO_MODELS`). Runs on the CPU. The video files stay on
the computer and are not uploaded anywhere by the scripts; the AI agent sees only what it opens to do the work: small
preview frames (contact sheets), measurements and transcripts. Say this if the user asks about privacy.

## Workflow

0. **Check the setup** once per machine: `python scripts/doctor.py`. It installs and downloads nothing by itself.
   - If `problems` lists ffmpeg or Python, give the user the `fix` line for their system and wait.
   - If it returns `ask_user_first`, show the user exactly what it lists (packages, or each model with its source
     and size) and **ask before going on**. Only after a clear yes run the `then_run` command it gives
     (`doctor.py --install --yes`, `doctor.py --models core,whisper-small --yes`). Ask for the Whisper model only
     when subtitles, interview cleanup or question cutting is wanted; offer `whisper-base` if space or time is short,
     and `whisper-medium` or `whisper-large-v3` when the subtitles go to a client (slower, clearly better in Turkish).
   - If the user says no, carry on: without the core models voices are not detected and cleaning uses ffmpeg's
     own denoiser; without Whisper there are no subtitles, filler cuts or question cuts. Say so once.
1. **Find the footage.** Ask for the folder if it is not clear. Originals are never moved, renamed or
   deleted; everything is written to `FOLDER/_footage_log/` (or `~/footage_logs/NAME` when the folder is read-only;
   `-o` chooses another place). Ask what it is for: a **vlog** (someone talks to the camera, often handheld, while
   walking and showing things) or a documentary, event or interview. For a vlog put `"style": "vlog"` at the top
   of notes.json (or pass `--style vlog`): handheld talking is then kept whole instead of being cut as shaky.
   4K and HEVC files are slow to scan (about 6 min per minute of 4K HEVC on 2 cores). If scan's `tip` says so
   and the shoot is long, offer to scan 1080p proxies made with ffmpeg first and say how long the full scan
   would take. If the files must be uploaded to a cloud session, files over 400 MB may not transfer: ask for
   1080p copies or for the skill to run on the user's own computer.
2. **Scan.** `python scripts/scan.py FOLDER` → prints a JSON summary. Read `_footage_log/clips.json`.
   The summary's `minutes` gives steady footage and talking time: when the user wants a set length, tell them
   now if the material is short (for a 15-minute film, 7 steady minutes and no talking is not enough).
   Report `warning` (mixed frame rates) at once. Clip ids stay with their file: re-scanning a folder with new
   files keeps the old ids and the notes. `flags` are faults; `info` (voices) is not a fault.
3. **Look at every contact sheet** in `_footage_log/sheets/` (6 frames per clip with timecodes).
   Describe only what you can see. Combine it with the measurements: `flags`, `quality`,
   `usable_segments`, `camera`, `audio`. `audio.speech_segments` lists where voices are heard (wind and engines are mostly ignored). A clip with voices
   is not always an interview: people may talk off camera. Give `talking` only when the frames show someone
   speaking; otherwise mention "voices in background" in the description.
4. **Write `_footage_log/notes.json`** (schema below). For each clip: a one-line description
   (subject, place, light, action), shot size, 2–5 tags, a 1–5 rating, a role and the best in/out
   inside a usable segment. Then a `sequence` of clip ids for the rough cut.
5. **Clean the sound** when clips have voices or the user asks: `python scripts/clean_audio.py _footage_log_path`
   (`--strength light|medium|strong`, default medium; `--clips C002,C005` or `--all`). It writes
   `_footage_log/clean/*_clean.mp4` and `clean.json` with voice and noise levels before/after. Quiet B-roll is
   left alone by default: its wind and birds are atmosphere, not noise. Tell the user how much clearer the
   voices got (`voice_over_noise_db_before` → `_after`) and suggest listening to one clip before using it.
6. **Subtitles** when clips have speech or the user asks: `python scripts/subtitles.py _footage_log_path --lang auto`
   (or a fixed code such as `tr`, `en`; `--model base|small|medium|large-v3`, downloaded first with doctor.py). Speech is written in the language spoken.
   Report each clip's `confidence`: under 0.75 the words are probably partly wrong (distant voices, wind, dialect);
   say so and suggest checking the `.srt`. Never present a low-confidence transcript as what someone said.
   **Other languages:** `python scripts/translate_subs.py _footage_log_path --prepare en,de,fr,es,ar` writes
   `subs/to_translate.json`. Translate every line yourself into each language, subtitle-style (short, natural,
   names kept, same number of lines in the same order), write `subs/translated_<lang>.json` as
   `{"C005": ["line", ...]}`, then run `--apply en,de,fr,es,ar`. Right-to-left languages are handled.
   **Interviews:** to keep only the answers, run `python scripts/speakers.py _footage_log_path` and then tighten.py
   with `--drop-interviewer`. Report `loudness_gap_db` and the number of interviewer sentences found; if
   `separable` is false the voices were too alike and nothing was cut: say so (a lavalier on the interviewer, or a
   second clip of the questions, makes them separable). Show the user the cut questions from `speakers.json` if
   they want to check.
   **Talking clips:** after subtitles, `python scripts/tighten.py _footage_log_path` cuts filler sounds (eee, ııı, um),
   stutters and pauses over 0.7 s (`--pause`, `--keep`, `--strong` also cuts stand-alone "şey/yani/like"). Report how
   many seconds it saved and what it cut; `tight/<id>_cuts.json` lists every cut for checking. No cut ever touches a
   word that stays: a cut that would clip a word is narrowed or dropped (a few "eee" left in beat half a word), and
   `words_touched` must be 0. Whisper's word times can be 0.1-0.3 s off, so they only say *what* to cut: every cut
   edge is then moved to the nearest quiet moment in the clip's own sound, so no letter is clipped. A filler that
   runs into the next word with no gap is left in (`fillers_left_joined`). `edges_on_sound` must be 0; if it is
   not, listen at each time in `listen_at_s` and tell the user, or drop that cut from `<id>_cuts.json`.
   `--no-snap` turns this off (only to compare). A phone often records the first 0.3 s of a clip as silence, so a
   clip that starts on a word has lost its first syllable: say so, it cannot be repaired in the edit.
   `--render --clean --grade --subs-burn` renders a watchable preview; `--punch-in 1.15`
   zooms every other piece a little so the jump cuts read as a change of angle. If speakers.py ran and the questions
   are kept, the second voice's subtitles are yellow italic with a leading dash.
7. **Colour** when the user wants a consistent or finished look. If a clip is flagged *flat picture: probably log
   footage*, ask which camera profile it is (F-Log, F-Log2...) and pass `--input-log flog` first: it converts the log
   picture to normal colour with the manufacturer's curve, then matching and looks work on the converted picture.
   Other log profiles (S-Log3, V-Log, C-Log, Apple Log) are not built in yet: ask for the manufacturer's conversion LUT
   and pass it with `--lut`, or convert in the editor. First show the choices:
   `python scripts/grade.py _footage_log_path --preview` renders one frame in all 15 looks
   (`grade/looks_preview.jpg`); show it and let the user pick. Then
   `python scripts/grade.py _footage_log_path --look film` (`--look-strength 0.6` for a lighter touch),
   or `--reference photo.jpg` to take the colours of a photo or film still they like, or `--lut their.cube`.
   `--neutral` removes the shoot's overall colour cast too; `--strength` sets how hard clips are matched
   (lower it for dusk or golden hour). `--export` writes graded full-quality copies; `--export-luts DIR` writes
   the whole look library as `.cube` files for Premiere, Resolve, Final Cut or CapCut.
   Looks: documentary, warm, golden, cool, film, teal_orange (skin protected), moody, vintage, matte, pastel,
   nordic, vivid, night, bw, bw_contrast. Look at one before/after frame before calling it good.
8. **Report.** `python scripts/report.py _footage_log_path --reel --clean --stabilize --grade --subs --lang tr`
   (drop the flags for steps that were skipped). `--stabilize` smooths handheld micro-shake in the reel with a slight
   zoom; it does not rescue clips that are shaky overall, which stay out. `--subs` burns only transcripts with
   confidence ≥ 0.75 (`--subs-min-conf`), in the spoken language or `--subs-lang de`, and always writes
   `selects_reel.srt` plus `selects_reel.<lang>.srt` for every translated language.
9. **Timeline** for the editor: `python scripts/timeline.py _footage_log_path [--clean] [--tight]` writes
   `timeline/rough_cut.fcpxml` (Final Cut: File > Import > XML; Resolve: File > Import > Timeline),
   `rough_cut_premiere.xml` (Premiere: File > Import), `rough_cut.srt` (+ one per translated
   language) and `rough_cut.cube` (the chosen look, to put on an adjustment layer).
   **A film of a given length** ("make me a 15-minute documentary from these 300 clips"): add `--target 15`. It keeps
   the sequence, adds other clips rated 3+ when it needs more, keeps whole sentences in talking clips, shares the
   remaining time between B-roll shots (never shorter than `--min-shot`, 2.5 s) and drops the weakest shots when there
   are too many. Talking gets 75% of the time when there is B-roll (90% in vlog style; `--talk-share 0.8`).
   Clips with `segments` are kept in full. Report `warnings` and `fit` to the user: `result_s` against `target_s`, and its note (not enough usable footage;
   ended on a whole sentence). For interviews, read the transcript (`subs/subs.json`) and put the strongest quotes,
   in story order, in notes.json as `"segments": [[in, out], ...]` for that clip; they are cut sentence-safe and used
   instead of the clip's opening. Without them, a long interview is shortened at a sentence end.
   For many clips, look at contact sheets only for clips that pass the automatic checks (`usable_share` > 0.3), to
   save the user's usage; rate the rest from their scan data.
   `--size 1920x1080` sets the delivery size (default: the most common clip size, often 4K) and `--fps 25` the
   frame rate when clips are mixed.
   **B-roll over the interview** (documentaries, interviews, any talking that has other footage; do this by default when
   there is some): the interview and its sound run on V1, and the shots lie over it on V2, silent.
   - After timeline.py, `python scripts/broll.py _footage_log_path --list` prints what is said and when, the jump cuts,
     and the shots free to use.
   - Match them by meaning and write `"cutaways"` in notes.json: `{"over": "C001", "from": 126.3, "to": 130.9, "use": "C015"}`
     = while the person says the words at 126.3-130.9 s of the original clip, show C015. Show the thing when it is
     named (hands while they talk about the work, the violin when they mention music); 3-6 s a shot; do not reuse a shot.
     If the words name something by a name you do not know, ask the user which shot shows it.
   - **Screen time:** viewers drift off when one picture stays too long, and a talking face most of all. The face stays
     at most about 10 s without a new picture (`--face-max`; 6-8 for social media, up to 15 for a calm or emotional
     moment), a B-roll shot 3-6 s (`--shot-max`). Jump cuts do not count as a new picture: the framing is the same.
     broll.py lists every longer stretch in `face_too_long`, with the words spoken and their from/to. Work through the
     list, add cutaways that fit those words, run it again until it is empty or no fitting shot is left, and tell the
     user which stretches remain and what kind of shot would fill them. On a long stretch use two or three different
     shots in a row, or come back to the face for 4-8 s between them; do not space shots like a metronome.
   - Keep the face for the first seconds and for the emotional and most important lines, also inside a long stretch.
     A third to half of the talking covered is normal.
   - **Pace:** `--pace calm` (face 15 s, shot 9 s) for an observational documentary, `normal`, or `fast` for social media.
   - `"lead": true` on a cutaway lets the voice start under the picture before the face appears (a J-cut): good for the
     first words of the film and of a new subject. `"hold": 15` keeps a living shot longer (an animal, hands finishing a
     job): use it for one or two shots a film, where something goes on happening in the picture.
   - `python scripts/broll.py _footage_log_path --cover-cuts` places them and hides remaining jump cuts with unused
     steady shots. Those are marked `auto` and are NOT matched to the words: check each against the text and tell the
     user, or leave `--cover-cuts` out. Shaky shots are refused; `"keep": true` with `"in"` uses one anyway.
   - Look at a frame of every shot you place, from the part that is used: crew, cameras, microphones or someone
     yawning in the background are not measured by the scan.
   - Leave the B-roll out of `sequence`, or it also plays on its own. Run broll.py again after every timeline.py run,
     and before render.py. Prefer this to `--punch-in` for interviews.
   **CapCut project** (offer it first to CapCut users): `python scripts/capcut.py _footage_log_path --drafts DRAFTS_DIR
   --name "Project name"` after timeline.py and broll.py. The user sees the cut in CapCut's project list with the
   talking on the main track and the B-roll above it, linked to the original files, every edit point extendable.
   - DRAFTS_DIR: Windows `C:/Users/NAME/AppData/Local/CapCut/User Data/Projects/com.lveditor.draft`, Mac
     `~/Movies/CapCut/User Data/Projects/com.lveditor.draft`; CapCut's settings show it if it was moved. Ask before
     writing there. CapCut must be closed. The user needs one project of their own with a video on the timeline: it is
     read as the pattern for the format, never changed. A new folder is written; an existing name is refused.
   - Build the timeline at the camera's frame rate (`--fps 25`). If you work on proxies or copies, point the project at
     the originals with `--map` (see the script's help). In a cloud session write with `-o` and `--drafts-as`, then
     copy the folder over.
   - Say that it is experimental: the format is not official and a CapCut update can break it. If the project does not
     open, delete that one folder and use the numbered clips of render.py. Colour and subtitles are not in the project:
     give the user `rough_cut.cube` (Adjust > LUT) and `rough_cut.srt` (captions import).
   **Chapters and a cold open** (vlogs, YouTube): put `"chapters": [{"title": "1. DURAK · Göreme", "at": "C004"}, ...]`
   in notes.json (`at` = the clip that starts the chapter; `intro_title` names what comes before the first one).
   timeline.py writes `youtube_chapters.txt` (paste it into the YouTube description). `--cold-open 15` puts ~2 s of
   each of the strongest steady shots (rating 4–5) up front as a fast opening; with `--target` it counts in the length.
   **Finishing:** `python scripts/render.py _footage_log_path` after timeline.py:
   - `--capcut` (when capcut.py cannot be used): this writes the pieces as numbered clips
     (`timeline/capcut_clips/001_C011.mp4`, ...): select them all and drag them into CapCut, they land in order; add
     `rough_cut.srt` with CapCut's caption import. `--crf 18` default, `--crf 23` faster and smaller. The clips are cut
     exactly, with no spare frames: an edit point cannot be extended in CapCut, only in the XML timelines.
     B-roll goes to `timeline/capcut_broll/`, each file named with the time it belongs at (`B03_at_00m31.4s_C005.mp4`):
     the user puts them on an overlay track by hand.
   - `--music a.mp3,b.mp3,c.mp3`: the user's own music (ask for it: one track per chapter, e.g. an energetic one for
     the opening and calm ones for the rest). Writes `music_bed.wav` for the whole cut, to put at 0:00 on its own
     track: one track per chapter (looped with a crossfade if short, crossfaded between chapters), at `--duck -15` dB
     under speech and `--bed -9` dB between, fading out at the end. The music must never go in and out in the
     pauses between sentences: it goes down once before a stretch of talking, stays down through every pause
     shorter than `--hold 8` seconds, and comes back slowly (about 2 s) only when nobody speaks for longer. Each
     song's own quiet bars and fade-out are evened out too, because under talking they sound like the music
     dropping out (`--keep-dynamics` leaves them). Music that disappears under speech and pops back is the first
     thing a client hears as amateur: check `music_bed.wav` against the talking before sending anything. Only use
     music the user has the rights to (their own, generated for them, or licensed).
   - `--titles` shows each chapter title over its first 3 s; `--punch-in 1.15` softens jump cuts (off by default; on every
     cut of a long video it is too much); `--grade` bakes the
     colour in; `--edl` writes `rough_cut.edl` for other editors.
   - `--preview` writes `rough_cut_preview.mp4` (720p) with the music mixed in and the sound levelled to `--lufs -14`
     (YouTube's level) to watch first. Talking clips are cleaned to -16 LUFS by clean_audio.py (`--lufs`), which
     leaves room for the music.
   **Vertical:** for Reels/TikTok/Shorts, `python scripts/reframe.py VIDEO -o vertical.mp4 --subs file.srt`, or for a
   tightened talking clip `--words tight/<id>_tight_words.json`: big karaoke captions, 3–4 words a line, the word
   being said in yellow, placed above the caption area and the platform's buttons. Subtitles stay out of the bottom
   fifth either way.
   (`--aspect 4:5|1:1`, `--zoom 1.2` for a tighter crop). Give it a video without burned subtitles (render with
   tighten.py without `--subs-burn`, or the reel without `--subs`). Check `faces_found`: below ~50% the crop mostly
   stays centred, which suits landscapes but not interviews.
10. **Deliver**: the log (`footage_log.md`, and `footage_log.csv` for a spreadsheet), the selects reel,
   and a short summary in chat: how many clips, how many usable, the 3–5 strongest shots, what is
   missing for the story (e.g. "no wide establishing shot of the square", "no closing shot").

## notes.json

```json
{
  "title": "Göreme gezisi – ham görüntü",
  "style": "doc",
  "summary": "Two sentences on what the shoot covers and its strongest material.",
  "clips": {
    "C001": {"desc": "Noel pazarının girişi, akşam, ışıklar yanıyor, kalabalık yürüyor",
             "shot": "wide", "tags": ["pazar", "ışıklar", "kalabalık", "akşam"],
             "rating": 5, "role": "opener", "best_in": 1.5, "best_out": 7.0}
  },
  "sequence": ["C001", "C004", "C002"],
  "chapters": [{"title": "Balonlar", "at": "C004"}],
  "cutaways": [{"over": "C002", "from": 12.0, "to": 16.5, "use": "C007"}]
}
```

- `shot`: `wide`, `medium`, `close`, `detail`, `aerial`, `pov`, `selfie`, `insert`.
- `rating`: 5 must use · 4 strong · 3 usable filler · 2 only if needed · 1 unusable.
- `role`: `opener`, `establishing`, `b-roll`, `detail`, `people`, `transition`, `highlight`, `ending`, `talking`, `skip`.
- `best_in` / `best_out` in seconds, inside a `usable_segments` range when there is one.
- Optional `segments`: `[[in, out], ...]` for talking clips, the quotes to use, in story order. They are never
  split or dropped: shake inside them is only a warning, and `--target` fits the rest around them.
- Optional `cutaways` (B-roll over talking, step 9), `chapters` and `intro_title`.
- `style`: `vlog` or `doc` (default). Vlog keeps handheld talking whole, gives talking 90% of `--target`
  (`--talk-share`), and tighten.py only shortens pauses over 2.5 s, so moments where the camera turns to show
  something stay.

## Cut rules (enforced by report.py)

- **Shaky pictures are cut out, talking is not.** Inside a clip every shaky moment is cut around. A clip that
  shakes for more than a quarter of its length is left out unless the chosen range holds a steady moment of 2 s or
  more; then that moment is used. In vlog style, and in `segments` of any style, talking is kept whole even
  when handheld (selfie talk while walking is normal in a vlog).
- **Only steady shots or deliberate moves.** `bad_ranges` lists `sudden move` (whip pan, swinging the camera
  away, covering or lowering it, often at the start or end of a clip) and `shake`, with a quarter-second
  margin. A slow, even pan is fine. report.py keeps the longest clean piece; if none is 1 s long the clip is
  left out of the reel. Don't choose in/out points inside these ranges.
- **Never cut a sentence in half.** If an in/out point lands inside `audio.speech_segments`, report.py moves it
  to the start or end of the sentence, or drops the half sentence when extending would run into a bad camera
  moment. If talking never stops in a clip, the clean picture wins and the log says so.
- In the reel, quiet clips run up to 4 s (`--reel-max`) and talking clips up to 12 s of whole sentences
  (`--reel-max-talk`). Every change is listed under "Cut points adjusted" in the log; mention them to the user.

## Rating and ordering rules

- Measurements decide technical faults; your eyes decide content. A sharp, steady clip of nothing is a 2.
  A slightly soft clip of a unique moment can still be a 4: say why.
- `soft`, `shaky`, `dark` and `blown` shares above 0.5 cap a clip at 2 unless the moment is unique.
- Very short clips (< 2 s) are transitions at best.
- Vertical clips: note them; they suit Reels/Shorts but need reframing for a 16:9 vlog.
- **Sequence** like an editor: establish the place (wide) → move closer (medium, details) → people and
  action → the highlight → a calm ending. Alternate shot sizes; avoid two near-identical shots in a row;
  keep the order of time of day unless the story needs otherwise.
- Never invent places, names or events that the frames don't show. If unsure, write "?" in the description.

## Shape of a portrait documentary (a person and their work)

A pattern to offer, not a rule; follow the user's own style when they have one or show you a film of theirs.
- **Open without words:** one shot with texture and its own sound (a tool, a machine, a sign), the title, then 1-3 s
  pictures of the place, wide to close, over music. The first sentence may wait about a minute in a 10-minute film,
  a few seconds in a 1-minute one.
- **Bring the voice in before the face** (`"lead": true`), and show the face soon after.
- **Mix two kinds of talking** when the footage has them: the sit-down interview, and the person talking while working.
- **Leave room to breathe:** between two subjects put 10-25 s without speech, with the place's own sound (hands,
  street, an animal). List such clips in `sequence` between talking clips. One long interview clip stays in one piece on
  the timeline: tell the user where a breath would fit (seconds and the words before it), so they can open a gap there.
- **Music only where nobody speaks;** under speech, room sound or silence. For that pass `--duck -60` to render.py, and
  tell the user when speech covers most of the film, since the music will then hardly be heard.
- **Vary the length:** short pictures in the opening, 4-7 s in the body, one or two long ones.
- **Close on details, then one long wide shot** that leaves the person or the place, then the credits.

## Limits

- It makes a rough cut, not a finished edit: music, chapter titles and B-roll are laid in, but there are no transitions
  or motion graphics, and the fine cut is the editor's. Premiere, Resolve and Final Cut get
  an editable timeline; CapCut gets a project (experimental) or numbered clips.
- Voice detection can miss speech buried under strong wind; check interview clips by ear.
- Sharpness is judged on the sharpest part of 960-px frames, relative to the whole shoot: a sharp face on a
  blurred background passes, but a uniformly soft camera won't be flagged as soft.
- Place names and other proper names are often misspelt: pass `--words "Kapadokya,Göreme,Ihlara"` to subtitles.py,
  and fix what still comes out wrong with `--fix "Göremi=Göreme"` (with `--recue` it fixes saved subtitles).
- Subtitles are as good as the sound: close, clear voices transcribe well; distant or overlapping voices in wind
  come out partly wrong and must be checked. Turkish works best with `medium` or `large-v3`.
- Stabilisation smooths small handheld jitter; it cannot fix whip pans or heavy shake.
- Colour matching evens out clips of one shoot; looks and LUTs are starting points, not a colourist's grade.
  A reference match copies overall colour and contrast, not lighting.
- Translations are only as right as the transcript they come from; check low-confidence lines first.
- Interviewer detection relies on the interviewer being off-mic (quieter) or clearly different in pitch; two people
  on one mic at the same distance may not separate.
- Cut edges are placed on quiet moments, measured against the clip's own background. In a loud place (a night
  market, music playing) there may be no quiet moment near a filler; that filler stays in, and the background
  still jumps a little at every jump cut.
- Subtitles made from Whisper's word times can run up to a second or two early or late after tightening. Before
  burning them in for a client, check every line's first word against the sound, not only the text.
- Filler cutting only finds sounds Whisper wrote down; fillers it skipped stay in. Very tight jump cuts can feel abrupt:
  raise `--keep` for a calmer rhythm. Pieces under 0.5 s between two cuts (`--min-piece`) are joined to a neighbour
  so nothing flashes on screen; a filler next to a short word may then stay.
- Vertical reframing follows faces; with nobody in frame it holds its position. Two people talking get the one who
  was on screen first; very wide two-shots may need a manual crop.
- Log detection is a hint (no true blacks + washed-out colour); a foggy or hazy shot can look similar. A single flat
  clip in a shoot that is otherwise not log is treated as a grey subject, not log.
- Noise cleaning is made for speech. Music and singing can sound watery; use `--strength light` or skip them.
- Sentences are found from pauses in the voice, not from words, so a very fast talker with no pauses may still
  be cut between two words.

## Licence

Free to use, also for paid client work. Do not sell the skill or republish the scripts: see `LICENSE.md`.
Every script runs on its own (no imports between scripts); models download only through doctor.py, after the user agrees.
