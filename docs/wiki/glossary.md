# Glossary

Terms used by the wiki, the platform catalogue and the conformance kit. Each
definition is written in our own words; names of commercial products are used
only to identify the era.

## artifact

A real output a target produces: a ROM, disk or tape image, a `.COM` file, a
paper-tape image, a source deck or a transcript. The platform declares its
kind, format and hard budgets; the plan declares what the showcase builds.

## conformance

The pack skeleton's own gate: it must build, boot, read input, draw, make
sound and save where the platform can, and record the result. A pack that
fails conformance is not listed, and conformance is only the first step
before a showcase and a ROM-bound QA run.

## cut sheet

The record of what a demake changed: which features were kept, compressed,
substituted or dropped, and why. See a showcase's generated cut sheet and the
feature disposition table in the wiki matrix.

## disposition

The action taken for one source feature on one target: keep, compress,
substitute or drop. The matrix page shows dispositions per showcase; the
rationale and era replacement explain what the player sees instead.

## era replacement

The period-appropriate stand-in for a modern feature that cannot exist on the
target: a D-Pad reticle instead of a mouse cursor, a beep instead of voice,
or a printed line instead of a live notification.

## listed pack

A target pack whose `platform.yaml`, sources and conformance result pass the
repository checks. Listing is not shipping: a listed pack may still have no
showcase and no ROM-bound QA evidence.

## profile

A display variant inside one target pack. Profiles narrow or replace the
base platform's display and input: the IBM PC adapters, for example, are
profiles of the single `dos` pack, not separate packs.

## target pack

A directory under `targets/` describing one machine family: its platform
metadata, source citations, conformance plan and optional profiles. A pack is
the unit of listing and toolchain checking.

## ui_paradigm

The interaction model a target supports best: `tilemap`, `bitmap`, `text_grid`,
`window_gui`, `block_form`, `line_printer` and other period shapes. It drives
which scaffold `dmk new-target` writes and what a demake may reasonably do.

## verifier

The build-time checker for an artifact kind: it confirms the produced file
exists and respects the platform's budget (size, columns, lines, duration or
charset). A verifier checks an artifact, not gameplay; gameplay needs QA.
