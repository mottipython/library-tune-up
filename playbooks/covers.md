# Playbook: covers

## Real covers first
`tuneup covers` gives every album folder without a cover image a `cover.jpg`: Cover Art Archive
(via MusicBrainz) for releases, the official live release when a show was released, phish.in's show
art for Phish, and only then a generated poster (`--no-generate` turns that off). Existing
`cover.*`/`folder.*`/`front.*` images are never replaced by this command.

## Painted covers for live shows
For shows without real art (or with only a generated poster):

1. `tuneup covers prompts` writes `work_dir/cover_prompts.md` (one entry per show) and
   `cover_prompts.slugs.tsv` (which image goes where, and the text that will be added).
2. **Your job:** rewrite each entry's `Paint:` line into a specific scene. Use what you know or can
   look up about:
   - **the venue**: its architecture, size, setting (an art-deco theatre, a hockey arena, a field
     at a festival, a beach-town bar), as it looked in that year;
   - **the season and weather**: a snowy March night upstate, a humid July evening by the water;
   - **the era**: crowd clothes, cars, posters, lighting of that decade;
   - **the music**: one visual nod to a song from the show (the `long jams` listed), as an image,
     never as words;
   - **the band's visual world**, described generically: "a psychedelic skull motif", "a
     hand-drawn fishbone pattern", "a rose garland in 1960s San Francisco poster style".
   Make each one different. Keep the bottom third calm and dark (the text band goes there).
3. The human pastes `prompts/cover-art.md` plus the entries into an image model (Gemini, ChatGPT,
   or any other), saves each image under its exact file name in one folder.
4. `tuneup covers place work_dir/cover_prompts.slugs.tsv IMAGE_FOLDER` crops each to a square,
   adds the band / date / venue band of text, and saves `cover.jpg`. A previous `cover.jpg` is moved
   to staging first; `tuneup undo` reverses it all.
5. Review the placed covers with the human; redo any that do not fit. Then `tuneup embed-covers`.

## Trademarks
Band logos and iconography may be trademarks. For a personal library, asking an image model for
a motif in that spirit is the human's call. This kit describes motifs in words only and ships no
band artwork. Never ask for a logo with lettering; the text is added by `covers place`.
