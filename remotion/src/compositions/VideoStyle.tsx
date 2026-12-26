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

// A hard two-line clamp can drop the end of long Chinese captions. Fit to the
// available width first and split very long sentences into timed pages.
export const captionPage = (text: string, progress: number, width: number, preferred: number) => {
  const chars = Array.from(text.trim());
  const capacity = Math.max(2, Math.floor(width / (preferred * .76)) * 2 - 2);
  const pages = Math.max(1, Math.ceil(chars.length / capacity));
  const page = Math.min(pages - 1, Math.floor(Math.max(0, progress) * pages));
  const start = Math.round(page * chars.length / pages);
  const end = Math.round((page + 1) * chars.length / pages);
  const size = Math.min(preferred, Math.floor(width / (Math.ceil((end - start) / 2) + 1)));
  return {size, text: chars.slice(start, end).join('')};
};
