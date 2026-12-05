#include <gb/gb.h>
#include <gbdk/console.h>
#include <stdio.h>

void main(void) {
    DISPLAY_ON;
    SHOW_BKG;
    cls();
    gotoxy(2, 7);
    printf("DEMAKE SKELETON");
    gotoxy(3, 9);
    printf("GAME BOY DMG");
    while (1) {
        vsync();
    }
}
