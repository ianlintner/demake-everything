ifeq ($(strip $(PVSNESLIB_HOME)),)
$(error "Set PVSNESLIB_HOME (targets/snes/build.sh does this for you)")
endif

export ROMNAME := blockcraft93
export ROMTITLE := BLOCKCRAFT 93
# 4 KB battery-backed SRAM for world saves (ROM + RAM + battery)
export SRAMSIZE := 02
export CARTRIDGETYPE := 02

# Six SFX live as resident SPC samples in an .it soundbank (snesmod effects)
AUDIOFILES := sfx.it
export SOUNDBANK := soundbank

include ${PVSNESLIB_HOME}/devkitsnes/snes_rules

.PHONY: all musics

SMCONVFLAGS := -s -o $(SOUNDBANK) -V -b 5
musics: $(SOUNDBANK).obj

all: musics $(ROMNAME).sfc

clean: cleanBuildRes cleanRom cleanGfx cleanAudio
