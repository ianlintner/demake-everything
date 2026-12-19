# tty golden fixtures

Each `NAME.in` is the byte stream sent to the teleprinter device core (`web/tty/device.js`). Lines
starting with `#` are comments, real line breaks are ignored, and `\r`, `\n`, `\a`, `\\` and `\xNN`
stand for the bytes. `NAME.txt` is the expected `tty-text` transcript, written by hand (CR and LF are
real bytes, so `.gitattributes` marks it `-text`). `NAME.json` is the expected final device state.

`tests/js/tty/golden.test.mjs` checks the core against them. `tests/test_web_tty.py` runs every
`NAME.txt` through the `transcript_text` verifier with the limits of the spec 8.3 example.
