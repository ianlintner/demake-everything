// Paper picture (D8): the torn paper drawn the way the view draws it, onto a canvas-like surface.
// It takes the canvas and the ink lookup as arguments and reads no DOM and no clock; the ink lookup is
// the room's own (the same seeded values the screen shows), so the picture matches the screen.
import { COLUMNS } from './device.js';
import { LINE_PX } from './scroll.js';

export const CELL_PX = 10;                         // --cw in room.css
export const PAPER_PAD_X = 20;                     // paper margin left and right, as on screen
export const PAPER_WIDTH = COLUMNS * CELL_PX + 2 * PAPER_PAD_X; // 760
export const MARGIN_Y = 10;                        // blank paper above and below the lines
export const PAPER_COLOR = '#f1ecdc';              // --paper
export const INK_RGB = [20, 18, 16];               // --ink
const FONT = '16px "Courier New", ui-monospace, monospace';

export const paperSize = (lineCount) => ({ width: PAPER_WIDTH, height: lineCount * LINE_PX + 2 * MARGIN_Y });

// canvas: element-like { width, height, getContext('2d') }. lines: cell stacks per paper line.
// firstLine: the core's index of lines[0] (the ink is keyed by it). inkAt(line, column, depth) -> { opacity, dy }.
// Returns { width, height, data } (RGBA pixels).
export function drawPaper({ canvas, lines, firstLine, inkAt }) {
  const { width, height } = paperSize(lines.length);
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext('2d');
  ctx.globalAlpha = 1;
  ctx.globalCompositeOperation = 'source-over';
  ctx.fillStyle = PAPER_COLOR;
  ctx.fillRect(0, 0, width, height);
  ctx.fillStyle = `rgb(${INK_RGB.join(' ')})`;
  ctx.font = FONT;
  ctx.textAlign = 'center';
  ctx.textBaseline = 'middle';
  ctx.globalCompositeOperation = 'multiply'; // stacked glyphs darken, as on screen
  lines.forEach((cells, row) => {
    cells.forEach((stack, column) => {
      stack.forEach((char, depth) => {
        const { opacity, dy } = inkAt(firstLine + row, column, depth);
        ctx.globalAlpha = opacity;
        ctx.fillText(char, PAPER_PAD_X + column * CELL_PX + CELL_PX / 2, MARGIN_Y + row * LINE_PX + LINE_PX / 2 + dy);
      });
    });
  });
  ctx.globalAlpha = 1;
  const image = ctx.getImageData(0, 0, width, height);
  return { width, height, data: image.data };
}
