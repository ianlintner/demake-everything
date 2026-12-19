// Decoder for the fixture `.in` format (see tests/fixtures/tty/README.md), shared by tests that feed
// the golden inputs to the core. Not a test file: it registers nothing.
export function decodeInput(source) {
  const body = source.split('\n').filter((l) => !l.startsWith('#')).join('');
  return body.replace(/\\(x[0-9A-Fa-f]{2}|r|n|a|\\)/g, (_, e) => {
    if (e === 'r') return '\r';
    if (e === 'n') return '\n';
    if (e === 'a') return '\x07';
    if (e === '\\') return '\\';
    return String.fromCharCode(parseInt(e.slice(1), 16));
  });
}
