/* SNES conformance skeleton (SPEC-V2 section 5). Original code, no assets.
 *
 * Variables the QA plan reads by name:
 *   booted       1 once running
 *   presses      A button presses
 *   sound_writes writes to the SPC700 port (one per A press)
 *   saved_value  value read back from battery SRAM at boot (START saves 42)
 */
#include <snes.h>

u8 booted;
u8 presses;
u8 sound_writes;
u8 saved_value;

u8 sram_buf[2];
u16 pad;
u16 prev;

int main(void)
{
    consoleInitDefaultText(0);
    sram_buf[0] = 0;
    sram_buf[1] = 0;
    consoleLoadSram(sram_buf, 2);
    if (sram_buf[1] == 0x5A) {
        saved_value = sram_buf[0];
    }

    consoleDrawText(8, 10, "CONFORMANCE");
    consoleDrawText(10, 12, "SNES");
    bgSetGfxPtr(0, 0x3000);
    bgSetMapPtr(0, 0x6800, SC_32x32);
    setMode(BG_MODE1, 0);
    bgSetDisable(1);
    bgSetDisable(2);
    setScreenOn();
    booted = 1;

    while (1) {
        pad = padsCurrent(0);
        if ((pad & KEY_A) && !(prev & KEY_A)) {
            presses++;
            REG_APU00 = presses;
            sound_writes++;
        }
        if ((pad & KEY_START) && !(prev & KEY_START)) {
            sram_buf[0] = 42;
            sram_buf[1] = 0x5A;
            consoleCopySram(sram_buf, 2);
        }
        prev = pad;
        WaitForVBlank();
    }
    return 0;
}
