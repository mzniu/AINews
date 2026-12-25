import React from 'react';
import {AbsoluteFill, Easing, interpolate, spring} from 'remotion';
import {fonts} from '../lib/fonts';

export type DigitalNewsMotionData = {
  label: string;
  number?: string;
  unit?: string;
  qualifier?: string;
};

const chapterColors: Record<string, string> = {
  interpretation: '#B5AAFF',
  impact: '#79E7CD',
  ending: '#FFDB75',
};

export const DigitalNewsMotion: React.FC<{
  data: DigitalNewsMotionData;
  frame: number;
  fps: number;
  chapter: string;
}> = ({data, frame, fps, chapter}) => {
  const accent = chapterColors[chapter] || '#7DE9FF';
  const label = data.label.trim();
  const number = data.number || '';
  const elapsed = frame / fps;
  const reveal = (from: number, until: number) => interpolate(elapsed, [from, until], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: Easing.out(Easing.cubic),
  });
  const entry = reveal(0, 0.46);
  const labelEntry = reveal(number ? 0.16 : 0.06, number ? 0.58 : 0.5);
  const sweep = reveal(0.04, 0.76);
  const pulse = 0.55 + Math.sin(elapsed * 3.1) * 0.15;
  const isSuffix = data.qualifier === '左右';
  const numberSize = Math.min(178, 750 / (0.61 * number.length + 0.31 * (data.unit?.length ?? 0) + 0.35));
  const labelSize = Math.max(39, Math.min(number ? 52 : 78, 1000 / Math.sqrt(Math.max(1, Array.from(label).length * 16))));

  return (
    <AbsoluteFill data-digital-news-motion={number ? 'number' : 'text'} style={{
      overflow: 'hidden',
      justifyContent: 'center',
      alignItems: 'center',
      color: '#F2F7FF',
      background: `radial-gradient(ellipse at 50% ${50 + Math.sin(elapsed * 1.4) * 6}%, ${accent}28 0%, transparent 66%), linear-gradient(145deg, #162650 0%, #101833 62%, #0B1024 100%)`,
    }}>
      <AbsoluteFill style={{
        backgroundImage: 'radial-gradient(rgba(199, 222, 255, 0.43) 1.5px, transparent 2px)',
        backgroundSize: '24px 24px',
        backgroundPosition: `${elapsed * 9}px ${elapsed * -7}px`,
        maskImage: 'radial-gradient(ellipse, transparent 22%, black 86%)',
        opacity: 0.5,
      }} />
      <div style={{
        position: 'absolute', width: '82%', height: '61%', border: `1px solid ${accent}60`,
        borderRadius: '50%', opacity: entry * pulse,
        transform: `rotate(${(number ? 13 : 0) + Math.sin(elapsed * 1.2) * 7}deg) scale(${0.77 + 0.23 * entry})`,
      }} />
      <div style={{
        position: 'absolute', width: '89%', height: '69%', border: `2px dashed ${accent}65`,
        borderRadius: '50%', opacity: entry * 0.54,
        transform: `rotate(${-16 + (elapsed * 7) % 360}deg) scale(${0.82 + 0.18 * entry})`,
      }} />
      <div style={{
        position: 'absolute', inset: '9% 7%', borderRadius: 22,
        border: `1px solid ${accent}30`, opacity: entry,
      }}>
        {(['left', 'right'] as const).map((side) => <React.Fragment key={side}>
          <div style={{position: 'absolute', top: -1, [side]: -1, width: `${4 + 11 * sweep}%`, height: 24,
            borderTop: `3px solid ${accent}`, [side === 'left' ? 'borderLeft' : 'borderRight']: `3px solid ${accent}`,
            borderTopLeftRadius: side === 'left' ? 22 : 0, borderTopRightRadius: side === 'right' ? 22 : 0}} />
          <div style={{position: 'absolute', bottom: -1, [side]: -1, width: `${4 + 11 * sweep}%`, height: 24,
            borderBottom: `3px solid ${accent}`, [side === 'left' ? 'borderLeft' : 'borderRight']: `3px solid ${accent}`,
            borderBottomLeftRadius: side === 'left' ? 22 : 0, borderBottomRightRadius: side === 'right' ? 22 : 0}} />
        </React.Fragment>)}
      </div>
      <div style={{
        position: 'absolute', inset: 0, width: '34%', left: `${-43 + sweep * 186}%`,
        transform: 'skewX(-25deg)', opacity: Math.sin(Math.PI * sweep) * 0.46,
        background: `linear-gradient(90deg, transparent, ${accent}50, transparent)`,
      }} />
      <div style={{
        position: 'relative', width: '79%', maxHeight: '80%', textAlign: 'center',
        display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center',
      }}>
        {number ? (
          <div style={{display: 'flex', flexDirection: 'column', alignItems: 'center'}}>
            {data.qualifier && !isSuffix ? (
              <div style={{fontSize: 32, fontWeight: 750, color: accent, opacity: entry, marginBottom: 8}}>{data.qualifier}</div>
            ) : null}
            <div aria-label={`${data.qualifier && !isSuffix ? data.qualifier : ''}${number}${data.unit || ''}${isSuffix ? data.qualifier : ''}`} style={{
              display: 'flex', alignItems: 'baseline', justifyContent: 'center', whiteSpace: 'nowrap',
              fontSize: numberSize, fontFamily: fonts.inter, fontWeight: 900, lineHeight: 1.02,
              color: '#FFE279', textShadow: '0 5px 40px rgba(255,195,55,0.42), 0 9px 28px #050B21',
            }}>
              {Array.from(number).map((character, index) => {
                const digit = spring({frame: Math.max(0, frame - index * 2), fps, config: {damping: 15, stiffness: 142, mass: 0.65}});
                return <span key={index} style={{display: 'inline-block', opacity: Math.min(1, digit * 1.7),
                  fontVariantNumeric: 'tabular-nums', transform: `translateY(${(1 - digit) * 54}px) scale(${0.78 + 0.22 * digit})`}}>{character}</span>;
              })}
              {data.unit ? <span style={{marginLeft: 12, fontSize: numberSize * 0.41,
                fontFamily: fonts.notoSansSc, opacity: reveal(0.08, 0.39)}}>{data.unit}</span> : null}
              {isSuffix ? <span style={{marginLeft: 8, fontSize: 31, color: accent, opacity: entry}}>{data.qualifier}</span> : null}
            </div>
          </div>
        ) : null}
        <div style={{
          height: 5, width: `${(number ? 63 : 48) * sweep}%`, borderRadius: 8,
          background: `linear-gradient(90deg, transparent, ${accent} 40%, ${number ? '#FFE279' : '#FFF'} 63%, transparent)`,
          boxShadow: `0 0 28px ${accent}80`, marginTop: 22, opacity: 0.76 + pulse * 0.24,
          order: number ? 0 : 1,
        }} />
        <div style={{
          maxWidth: '100%', fontSize: labelSize, fontWeight: 800, lineHeight: 1.23,
          marginTop: number ? 22 : 0, overflowWrap: 'anywhere',
          opacity: labelEntry, transform: `translateY(${(1 - labelEntry) * 28}px)`,
          textShadow: `0 4px 24px ${accent}6B`,
        }}>{label}</div>
      </div>
    </AbsoluteFill>
  );
};
