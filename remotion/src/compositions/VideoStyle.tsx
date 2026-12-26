import React from 'react';
import {AbsoluteFill, useCurrentFrame, useVideoConfig} from 'remotion';
import {fonts} from '../lib/fonts';

export type VideoStyle = {
  preset: 'classic' | 'signal' | 'paper' | 'ember';
  caption: 'standard' | 'large';
  transition: 'cut' | 'soft';
};

const palettes = {
  signal: {
    background: '#07182B', ink: '#EFFAFF', accent: '#66F4DE', surface: '#0E3048',
    plate: '#C9FFF3', paper: false, radius: 28,
  },
  paper: {
    background: '#F5F1E6', ink: '#172D34', accent: '#AE3D1A', surface: '#FFFDF6',
    plate: '#173239', paper: true, radius: 10,
  },
  ember: {
    background: '#211316', ink: '#FFF6DF', accent: '#FF9959', surface: '#412024',
    plate: '#FFE2B9', paper: false, radius: 36,
  },
};
export type Palette = typeof palettes[keyof typeof palettes];
export const paletteFor = (style?: VideoStyle) =>
  style && style.preset !== 'classic' ? palettes[style.preset] : undefined;

export const StyledBackdrop: React.FC<{palette: Palette; index: number; count: number}> =
  ({palette: p, index, count}) => {
    const frame = useCurrentFrame();
    const {durationInFrames, width} = useVideoConfig();
    const progress = Math.min(1, (frame + 1) / durationInFrames);
    return <AbsoluteFill style={{background: p.background, color: p.ink, fontFamily: fonts.notoSansSc}}>
      <AbsoluteFill style={{
        backgroundImage: p.paper
          ? `radial-gradient(${p.ink}21 1px, transparent 1.5px)`
          : `radial-gradient(ellipse at 92% 12%, ${p.accent}22, transparent 52%), linear-gradient(120deg, ${p.surface}66, transparent 65%)`,
        backgroundSize: p.paper ? '20px 20px' : 'cover',
      }} />
      <div style={{position: 'absolute', left: '5%', right: '5%', top: '1.5%', height: 6, background: p.ink + '21'}}>
        <div style={{width: `${progress * 100}%`, background: p.accent, height: '100%'}} />
      </div>
      {count > 1 ? <div style={{
        position: 'absolute', left: '5%', bottom: '5.5%', fontSize: width * .026, fontWeight: 700,
        fontVariantNumeric: 'tabular-nums', letterSpacing: 3, display: 'flex', alignItems: 'center', gap: 16,
      }}>
        <div style={{width: width * .06, height: 6, background: p.accent}} />
        {String(index + 1).padStart(2, '0')} / {String(count).padStart(2, '0')}
      </div> : null}
    </AbsoluteFill>;
  };

// Keep the picture clock and the audio clock intact. Soften only the incoming picture.
export const pictureEntrance = (style: VideoStyle | undefined, local: number): React.CSSProperties => {
  if (style?.transition !== 'soft' || local >= .24) return {};
  const left = Math.pow(1 - Math.max(0, local) / .24, 2);
  return {opacity: 1 - .42 * left, transform: `translateY(${left * 12}px)`};
};

export const captionPlate = (p?: Palette): React.CSSProperties => p ? {
  background: p.plate, color: p.background, borderRadius: p.radius,
  fontWeight: 700, border: 'none', boxShadow: 'none', textShadow: 'none',
} : {};

const graphemes = new Intl.Segmenter('zh', {granularity: 'grapheme'});

// Measure the actual font instead of relying on CSS ellipsis or UTF-16 lengths.
// The same caption is shown for many frames. Only the page index depends on time.
function captionPages(text: string, width: number, preferred: number) {
  const glyphs = Array.from(graphemes.segment(text.trim().replace(/\s+/g, ' ')), g => g.segment);
  if (!glyphs.length) return [{text: '', size: preferred}];
  const ctx = typeof document === 'undefined' ? null : document.createElement('canvas').getContext('2d');
  if (ctx) ctx.font = `700 ${preferred}px ${fonts.notoSansSc}`;
  const measure = (s: string) => ctx ? ctx.measureText(s).width : Array.from(s).length * preferred;
  const offsets = [0];
  for (const glyph of glyphs) offsets.push(offsets[offsets.length - 1] + measure(glyph));
  const available = Math.max(1, width - 8);
  const total = offsets[glyphs.length];
  const count = Math.min(glyphs.length, Math.max(1, Math.ceil(total * .8 / (2 * available))));
  const boundary = (lo: number, hi: number, goal: number) => {
    let best = lo, score = Infinity;
    for (let i = lo; i <= hi; i++) {
      const left = glyphs[i - 1], right = glyphs[i];
      const awkward = /^[，。！？、；：）”」,.!?]/.test(right) ||
        (/[a-z0-9]/i.test(left) && /[a-z0-9]/i.test(right));
      const cost = Math.abs(offsets[i] - goal) + (awkward ? preferred * 1.5 : 0);
      if (cost < score) { score = cost; best = i; }
      if (offsets[i] > goal + 2 * preferred) break;
    }
    return best;
  };
  const pages = [];
  let from = 0;
  for (let i = 1; i <= count; i++) {
    const to = i === count ? glyphs.length :
      boundary(from + 1, glyphs.length - count + i, total * i / count);
    const split = to - from > 1 && offsets[to] - offsets[from] > available
      ? boundary(from + 1, to - 1, (offsets[to] + offsets[from]) / 2) : to;
    const lines = [glyphs.slice(from, split).join('')];
    if (split < to) lines.push(glyphs.slice(split, to).join(''));
    const widest = Math.max(available, ...lines.map(measure));
    // Compute the ratio first. A fractional viewport can round (62 * width) / width down to 61.
    pages.push({text: lines.join('\n'), size: Math.max(1, Math.floor(preferred * (available / widest)))});
    from = to;
  }
  return pages;
}

export function useCaptionPage(text: string, progress: number, width: number, preferred: number) {
  const pages = React.useMemo(() => captionPages(text, width, preferred), [text, width, preferred]);
  return pages[Math.min(pages.length - 1, Math.floor(Math.max(0, progress || 0) * pages.length))];
}
