# Local Momo greeting

`momo-greeting-v1.mp3` is a short original, non-personal English utterance:
"Hello! Let us learn together." It was generated offline with the Flite voice
already used for bundled classroom clips. It is only the initial gesture
handoff, not a lesson recording, speaking assessment, or provider-generated
narration. The private classroom audio is requested separately through the
authorized current-activity endpoint.

Reproduce with:

```sh
ffmpeg -f lavfi -i "flite=text='Hello! Let us learn together.':voice=slt" \
  -ar 24000 -ac 1 -codec:a libmp3lame -q:a 5 momo-greeting-v1.mp3
```
