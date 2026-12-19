import { humanize, tokenizeInline, toBlocks } from '../js/lib/text.js';

describe('toBlocks', () => {
  it('splits paragraphs, bullet lists and numbered lists', () => {
    expect(toBlocks('One.\n\nTwo\n- a\n- b\n\n1. first\n2) second')).toEqual([
      { type: 'p', text: 'One.' },
      { type: 'p', text: 'Two' },
      { type: 'ul', items: ['a', 'b'] },
      { type: 'ol', items: ['first', 'second'] },
    ]);
  });
  it('handles Windows line endings, stray blank space and empty text', () => {
    expect(toBlocks('  A\r\n\r\n\r\nB  ')).toEqual([{ type: 'p', text: 'A' }, { type: 'p', text: 'B' }]);
    expect(toBlocks('')).toEqual([]);
    expect(toBlocks(null)).toEqual([]);
  });
  it('keeps markup as plain text', () => {
    expect(toBlocks('<b>x</b>')).toEqual([{ type: 'p', text: '<b>x</b>' }]);
  });
});

describe('tokenizeInline', () => {
  it('finds links and leaves sentence punctuation out of them', () => {
    expect(tokenizeInline('See https://example.org/a, then (https://example.org/b).', new Set())).toEqual([
      { type: 'text', text: 'See ' },
      { type: 'link', href: 'https://example.org/a', text: 'https://example.org/a' },
      { type: 'text', text: ', then (' },
      { type: 'link', href: 'https://example.org/b', text: 'https://example.org/b' },
      { type: 'text', text: ').' },
    ]);
  });
  it('turns [n] into a citation only when that source exists', () => {
    expect(tokenizeInline('A [1] and B [7].', new Set([1]))).toEqual([
      { type: 'text', text: 'A ' },
      { type: 'cite', n: 1 },
      { type: 'text', text: ' and B [7].' },
    ]);
  });
  it('leaves everything else as plain text, markup included, and gives no parts for an empty line', () => {
    expect(tokenizeInline('<img src=x onerror=alert(1)>', new Set())).toEqual([{ type: 'text', text: '<img src=x onerror=alert(1)>' }]);
    expect(tokenizeInline('', new Set())).toEqual([]);
  });
});

describe('humanize', () => {
  it('turns server names into words', () => {
    expect(humanize('emergency_department')).toBe('emergency department');
    expect(humanize(null)).toBe('');
  });
});
