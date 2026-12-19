// Scrollback model (D7). DOM-free and clockless: the view feeds it wheel and drag movements and new
// output, and reads one number back, the offset in pixels. Offset 0 is the print line (the newest line
// at the platen); a larger offset shows older paper. The limit is the paper above the visible lines.

export const LINE_PX = 20; // one line of paper; the same figure as --lh in room.css

// options.visibleLines: lines of paper showing. options.lineHeight: pixels per line.
export function createScroll({ visibleLines, lineHeight = LINE_PX }) {
  let total = 0;      // lines on the roll (since the last tear), the open line included
  let offset = 0;
  let dragY = null;   // pointer position of the last drag event; null when not dragging

  const max = () => Math.max(0, (total - visibleLines) * lineHeight);
  const clamp = (value) => Math.min(max(), Math.max(0, value));

  return {
    max,
    offset: () => offset,
    atPrintLine: () => offset === 0,
    dragging: () => dragY !== null,

    setTotal(lines) { total = Math.max(0, lines); offset = clamp(offset); },

    scrollBy(px) { offset = clamp(offset + px); return offset; },

    // Wheel: a negative deltaY (wheel up) reads back. mode is the DOM deltaMode: 0 pixels, 1 lines, 2 pages.
    wheel(deltaY, mode = 0) {
      const px = mode === 1 ? deltaY * lineHeight : mode === 2 ? deltaY * visibleLines * lineHeight : deltaY;
      offset = clamp(offset - px);
      return offset;
    },

    // Drag: pulling the paper down shows older lines, as a finger on a touch screen does.
    dragStart(y) { dragY = y; },
    dragMove(y) {
      if (dragY === null) return offset;
      offset = clamp(offset + (y - dragY));
      dragY = y;
      return offset;
    },
    dragEnd() { dragY = null; },

    // New output: go back to the print line. Returns whether the view moved.
    snap() {
      const moved = offset !== 0;
      offset = 0;
      return moved;
    },
  };
}
