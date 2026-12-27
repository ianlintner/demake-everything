# tty-asr33 conformance skeleton

`program.tty` is run by `../../vm.mjs`; `input.json` holds the keys of each power-on. The second and
third run the same instructions with different keys and a different tape, so printed literals cannot
stand in for input or read-back. The build reads this directory and nothing else. `../expected/` is hand-written evidence that only QA reads.
