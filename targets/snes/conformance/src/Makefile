ifeq ($(strip $(PVSNESLIB_HOME)),)
$(error "Set PVSNESLIB_HOME (targets/snes/build.sh does this for you)")
endif

export ROMNAME := conformance
export ROMTITLE := DMK CONFORMANCE
# 2 KB battery-backed SRAM (ROM + RAM + battery)
export SRAMSIZE := 01
export CARTRIDGETYPE := 02

include ${PVSNESLIB_HOME}/devkitsnes/snes_rules

.PHONY: all

all: $(ROMNAME).sfc

clean: cleanBuildRes cleanRom cleanGfx
