# tty-asr33 conformance skeleton

`program.tty` is run by `../../vm.mjs`; `input.json` holds the keys of each power-on (the second one
gets none: what it prints back can only come from the tape). The build reads this directory and nothing
else. `../expected/` is hand-written evidence that only QA reads.
