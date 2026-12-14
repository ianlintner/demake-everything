# SNES conformance skeleton

`main.c` is the smallest program that satisfies the six probes (SPEC-V2 section 5). The sound probe
writes the SPC700 port and counts the write; it is recorded as `weak` until assert_audio exists.
Build with `python3 -m dmk build targets/snes/conformance`; run `python3 -m dmk conformance snes`.
