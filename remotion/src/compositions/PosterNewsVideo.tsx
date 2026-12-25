import React from 'react';
import {
  AbsoluteFill,
  Audio,
  Easing,
  Img,
  Sequence,
  interpolate,
  staticFile,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import {BGM_VOLUME} from '../lib/bgmVolume';
import {fontStyleForId} from '../lib/mediaFonts';
import type {PosterClip, PosterNewsProps, PosterTitleLine, PosterTitleTone, PosterTone} from '../lib/types';
import {useMediaFontFaces} from '../lib/useMediaFontFaces';
import {isGifPath, MediaLayer, resolveMediaSrc} from './MediaLayer';

const DEFAULT_PALETTE: Record<string, string> = {
  ink: '#060912',
  blue_a: '#1E40FF',
  blue_b: '#2E8CFF',
  ice: '#5CE1FF',
  violet: '#7C5CFF',
  gold_a: '#FFDE80',
  gold_b: '#EEB040',
  title_gold: '#FFD166',
  text: '#F0F4FA',
  body_text: '#DEE6F2',
  muted: '#8A98B0',
};

const DEFAULT_LAYOUT: Record<string, number> = {
  title_top_percent: 8,
  card_top_percent: 33,
  card_bottom_percent: 70.5,
  card_left_percent: 4,
  card_right_percent: 96,
  body_top_percent: 72.5,
  text_width_percent: 90,
};

const TITLE_LINE_STEP = 74;
const BODY_LINE_STEP = 46;
/** Unified media-window entrance (~0.45s @ 30fps). */
const CLIP_ENTER_FRAMES = 14;

const clipEnterStyle = (frame: number): React.CSSProperties => {
  const progress = interpolate(frame, [0, CLIP_ENTER_FRAMES], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: Easing.out(Easing.cubic),
  });
  const scale = interpolate(progress, [0, 1], [0.985, 1]);
  return {
    width: '100%',
    height: '100%',
    transform: `scale(${scale})`,
    transformOrigin: 'center center',
  };
};

type Box = {left: number; top: number; width: number; height: number};

const num = (value: unknown, fallback: number): number => {
  const parsed = Number(value);
  return Number.isFinite(parsed) ? parsed : fallback;
};

const toneColor = (tone: PosterTone, palette: Record<string, string>, isTitle: boolean): string => {
  if (tone === 'gold' || tone === 'turn') {
    return palette.title_gold;
  }
  if (tone === 'number') {
    return palette.ice;
  }
  return isTitle ? palette.text : palette.body_text;
};

const resolveAudio = (path?: string): string | undefined => {
  if (!path) {
    return undefined;
  }
  if (/^https?:\/\//.test(path)) {
    return path;
  }
  return staticFile(path.replace(/^\//, ''));
};

const Backdrop: React.FC<{width: number; height: number; palette: Record<string, string>}> = ({
  width,
  height,
  palette,
}) => {
  const s = width / 1080;
  const step = 54 * s;
  const sweeps: Array<{points: string; hair: [number, number, number, number]}> = [
    {points: `0,${150 * s} ${230 * s},0 ${290 * s},0 0,${205 * s}`, hair: [0, 232 * s, 330 * s, 0]},
    {
      points: `${width},${height - 205 * s} ${width - 290 * s},${height} ${width - 230 * s},${height} ${width},${height - 150 * s}`,
      hair: [width, height - 232 * s, width - 330 * s, height],
    },
  ];
  return (
    <AbsoluteFill style={{backgroundColor: palette.ink}}>
      <AbsoluteFill
        style={{
          background: `radial-gradient(circle at 85% 88%, ${palette.blue_a}33 0%, transparent 40%), radial-gradient(circle at 8% 5%, ${palette.violet}22 0%, transparent 34%)`,
        }}
      />
      <AbsoluteFill
        style={{
          backgroundImage:
            'radial-gradient(rgba(150,190,255,0.16) 1.5px, transparent 2px), linear-gradient(rgba(120,160,255,0.055) 1px, transparent 1px), linear-gradient(90deg, rgba(120,160,255,0.055) 1px, transparent 1px)',
          backgroundSize: `${step}px ${step}px`,
          backgroundPosition: `${-step / 2}px ${-step / 2}px, 0 0, 0 0`,
        }}
      />
      <svg width={width} height={height} style={{position: 'absolute', left: 0, top: 0}}>
        <defs>
          <linearGradient id="posterSweep" x1="0" y1="0" x2={width} y2="0" gradientUnits="userSpaceOnUse">
            <stop offset="0" stopColor={palette.blue_a} />
            <stop offset="1" stopColor={palette.ice} />
          </linearGradient>
          <filter id="posterGlow" x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation={14 * s} />
          </filter>
        </defs>
        {sweeps.map((sweep, index) => (
          <g key={index}>
            <polygon points={sweep.points} fill="url(#posterSweep)" filter="url(#posterGlow)" />
            <polygon points={sweep.points} fill="url(#posterSweep)" />
            <line
              x1={sweep.hair[0]}
              y1={sweep.hair[1]}
              x2={sweep.hair[2]}
              y2={sweep.hair[3]}
              stroke="rgba(220,240,255,0.67)"
              strokeWidth={2 * s}
            />
          </g>
        ))}
      </svg>
      <AbsoluteFill style={{background: 'radial-gradient(ellipse at center, transparent 58%, rgba(0,0,0,0.5) 100%)'}} />
    </AbsoluteFill>
  );
};

const easeOut = (t: number) => 1 - (1 - Math.min(1, Math.max(0, t))) ** 3;
const smooth = (t: number) => t * t * (3 - 2 * t);

// The visible margins carry the motion. The body stays fixed even on single-shot stories.
const LightWaves: React.FC<{
  width: number; height: number; palette: Record<string, string>; phase: number; strength: number;
  titleTop: number; panelBottom: number;
}> = ({width, height, palette, phase, strength, titleTop, panelBottom}) => {
  const tracks = [0, 1].map((side) => {
    const sign = side === 0 ? 1 : -1;
    const space = side === 0 ? titleTop : height - panelBottom;
    const unit = Math.max(0, Math.min(height, space / (side === 0 ? 0.064 : 0.108)));
    const y = side === 0 ? 0.01 * unit : height - 0.04 * unit;
    const points = Array.from({length: 65}, (_, index) => {
      const x = index / 64;
      const p = phase * sign + side * 2.3;
      const wave = (x * 1.28 + 0.18 * side) * Math.PI + p;
      return {
        x: x * width,
        y: y + (0.025 * Math.sin(wave) + 0.012 * Math.sin(x * 7 - p * 2)) * sign * unit,
        gap: (0.013 + 0.012 * Math.cos(wave + p)) * unit * sign,
      };
    });
    return [0, 1, 1.35].map((factor) =>
      points.map((pt, i) => (i ? 'L' : 'M') + pt.x + ' ' + (pt.y + factor * pt.gap)).join(' '));
  });
  return (
    <svg width={width} height={height} style={{position: 'absolute', inset: 0, opacity: strength, overflow: 'hidden'}}>
      <defs>
        <clipPath id="posterMargins">
          <rect width={width} height={Math.max(0, titleTop)} />
          <rect y={panelBottom} width={width} height={Math.max(0, height - panelBottom)} />
        </clipPath>
        <linearGradient id="edgeWave">
          <stop offset="0" stopColor={palette.blue_a} />
          <stop offset="0.54" stopColor={palette.ice} />
          <stop offset="1" stopColor={palette.violet} />
        </linearGradient>
      </defs>
      {tracks.map(([main, second, hair], i) => (
        <g key={i} fill="none" clipPath="url(#posterMargins)">
          {[88, 58, 34, 16].map((stroke, j) => (
            <path key={stroke} d={main} stroke={j < 2 ? palette.blue_a : 'url(#edgeWave)'}
              strokeWidth={height * stroke / 1920} opacity={[0.12, 0.14, 0.12, 0.12][j]} />
          ))}
          <path d={main} stroke="url(#edgeWave)" strokeWidth={height * 0.0022} opacity={0.86} />
          <path d={second} stroke={palette.violet} strokeWidth={height * 0.0018} opacity={0.64} />
          <path d={hair} stroke={palette.ice} strokeWidth={height * 0.001} opacity={0.32} />
        </g>
      ))}
    </svg>
  );
};

const PortraitHeadline: React.FC<{
  lines: PosterTitleLine[];
  font: React.CSSProperties;
  palette: Record<string, string>;
  box: Box;
  s: number;
  strength: number;
  seconds: number;
}> = ({lines, font, palette, box, s, strength, seconds}) => (
  <>
    {lines.map((line, i) => {
      const enter = easeOut((seconds - i * 0.075) / 0.42);
      const offset = (1 - enter) * strength;
      const sweep = (seconds - 0.22) / 0.9;
      return (
        <div key={i} style={{
          ...font, position: 'absolute', top: line.top, height: line.height,
          left: box.left, width: box.width, display: 'flex', alignItems: 'center', justifyContent: 'center',
          fontSize: line.fontSize, lineHeight: 1, color: palette.text, whiteSpace: 'pre',
          opacity: 1 - 0.30 * offset, transform: 'translateY(' + 12 * s * offset + 'px)',
          background: line.bar ? 'linear-gradient(90deg,' + palette.blue_a + ',' + palette.blue_b + ')' : undefined,
          borderRadius: 17 * s, overflow: line.bar ? 'hidden' : undefined,
        }}>
          {line.bar && strength > 0 && sweep > 0 && sweep < 1 ? (
            <div style={{
              position: 'absolute', top: 0, bottom: 0, width: '36%', left: (sweep * 150 - 43) + '%',
              transform: 'skewX(-22deg)', opacity: strength,
              background: 'linear-gradient(90deg,transparent,rgba(152,239,255,0.32),transparent)',
            }} />
          ) : null}
          <span style={{position: 'relative'}}>
            {line.runs?.length ? line.runs.map((run, j) => (
              <span key={j} style={titleRunColor(run.tone, palette)}>{run.text}</span>
            )) : line.text}
          </span>
        </div>
      );
    })}
  </>
);

const isStill = (clip: PosterClip, longRatio: number) =>
  !clip.isVideo && !clip.isGif && !isGifPath(clip.path) && (clip.aspect ?? 0) < longRatio;

const MovingStill: React.FC<{
  clip: PosterClip; box: Box; progress: number; index: number; strength: number;
}> = ({clip, box, progress, index, strength}) => {
  const position = index % 2 ? 1 - progress : progress;
  const scale = 1 - strength * 0.0875 * (1 - position);
  const src = resolveMediaSrc(clip.path);
  const visible = 1 - 2 * (clip.sideInset ?? 0);
  const aspect = (clip.aspect || box.height / box.width) / visible;
  const w = Math.min(box.width, box.height / aspect) * scale;
  const h = w * aspect;
  return (
    <AbsoluteFill style={{background: '#080C16', overflow: 'hidden', alignItems: 'center', justifyContent: 'center'}}>
      <Img src={src} style={{
        position: 'absolute', width: '100%', height: '100%', objectFit: 'cover',
        transform: 'scale(' + Math.max(1.16, 1 / visible) + ')', filter: 'blur(' + box.width * 0.026 + 'px)', opacity: 0.38,
      }} />
      <div style={{position: 'relative', width: w, height: h, overflow: 'hidden'}}>
        <Img src={src} style={{
          position: 'absolute', width: w / visible, height: h, left: (w - w / visible) / 2, objectFit: 'contain',
          filter: clip.gain ? 'brightness(' + clip.gain + ')' : undefined,
        }} />
      </div>
    </AbsoluteFill>
  );
};

const ClipView: React.FC<{
  clip: PosterClip; box: Box; longRatio: number; portrait: boolean;
  index: number; strength: number; previous?: PosterClip;
}> = ({clip, box, longRatio, portrait, index, strength, previous}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const total = Math.max(1, Math.round(clip.duration * fps));
  const aspect = clip.aspect ?? 0;
  const enter = {...(portrait ? {} : clipEnterStyle(frame)), filter: clip.gain ? 'brightness(' + clip.gain + ')' : undefined};
  const isGif = Boolean(clip.isGif) || isGifPath(clip.path);
  if (portrait && isStill(clip, longRatio)) {
    const progress = Math.min(1, frame / Math.max(1, total - 1));
    const fadeFrames = Math.min(Math.round(0.27 * fps), Math.floor(total / 3));
    const dissolve = strength > 0 && previous && isStill(previous, longRatio) &&
      Boolean(previous.caption?.archive) === Boolean(clip.caption?.archive) && frame < fadeFrames;
    return (
      <AbsoluteFill>
        {dissolve ? (
          <MovingStill clip={previous} box={box} index={index - 1} progress={1} strength={strength} />
        ) : null}
        <AbsoluteFill style={{opacity: dissolve ? smooth((frame + 1) / fadeFrames) : 1}}>
          <MovingStill clip={clip} box={box} index={index} progress={progress} strength={strength} />
        </AbsoluteFill>
      </AbsoluteFill>
    );
  }
  if (!clip.isVideo && aspect >= longRatio && !isGif) {
    const imageHeight = box.width * aspect;
    const travel = Math.max(0, imageHeight - box.height);
    const offset = interpolate(frame, [0, Math.max(1, total - 1)], [0, -travel], {
      extrapolateLeft: 'clamp',
      extrapolateRight: 'clamp',
    });
    return (
      <AbsoluteFill style={{overflow: 'hidden'}}>
        <AbsoluteFill style={enter}>
          <Img
            src={resolveMediaSrc(clip.path)}
            style={{width: box.width, height: imageHeight, transform: `translateY(${offset}px)`, display: 'block'}}
          />
        </AbsoluteFill>
      </AbsoluteFill>
    );
  }
  return (
    <AbsoluteFill style={{overflow: 'hidden', alignItems: 'center', justifyContent: 'center'}}>
      <AbsoluteFill style={{...enter, display: 'flex', alignItems: 'center', justifyContent: 'center'}}>
        <MediaLayer
          src={clip.path}
          width={box.width}
          height={box.height}
          objectFit={clip.isVideo && !portrait ? 'cover' : 'contain'}
          playbackRate={1}
        />
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

const DARK_TITLE = '#0E101A';

const titleRunColor = (tone: PosterTitleTone, palette: Record<string, string>): React.CSSProperties => {
  if (tone === 'dark') {
    return {color: DARK_TITLE};
  }
  if (tone === 'gradient') {
    return {
      background: `linear-gradient(90deg, ${palette.ice}, ${palette.violet})`,
      WebkitBackgroundClip: 'text',
      backgroundClip: 'text',
      color: 'transparent',
      WebkitTextFillColor: 'transparent',
    };
  }
  return {color: toneColor(tone as PosterTone, palette, true)};
};

const TitleSkewBar: React.FC<{
  variant: 'gold' | 'blue';
  palette: Record<string, string>;
  s: number;
  children: React.ReactNode;
}> = ({variant, palette, s, children}) => {
  const [c1, c2] = variant === 'gold' ? [palette.gold_a, palette.gold_b] : [palette.blue_a, palette.blue_b];
  return (
    <div
      style={{
        display: 'inline-block',
        transform: 'skewX(-12deg)',
        background: `linear-gradient(90deg, ${c1}, ${c2})`,
        padding: `${4 * s}px ${38 * s}px`,
        boxShadow: `0 ${8 * s}px ${18 * s}px rgba(0,0,0,0.35)`,
      }}
    >
      <div style={{transform: 'skewX(12deg)'}}>{children}</div>
    </div>
  );
};

const PosterTitleRuns: React.FC<{
  runs: Array<{text: string; tone: PosterTitleTone}>;
  fontSize: number;
  palette: Record<string, string>;
  shadow?: boolean;
}> = ({runs, fontSize, palette, shadow}) => (
  <span
    style={{
      fontSize,
      whiteSpace: 'nowrap',
      textShadow: shadow ? '0 6px 16px rgba(0,0,0,0.72)' : undefined,
    }}
  >
    {runs.map((run, index) => (
      <span key={index} style={titleRunColor(run.tone, palette)}>
        {run.text}
      </span>
    ))}
  </span>
);

const PosterVideoTitleLine: React.FC<{
  line: PosterTitleLine;
  palette: Record<string, string>;
  s: number;
}> = ({line, palette, s}) => {
  const runs =
    line.runs && line.runs.length
      ? line.runs
      : [{text: line.text, tone: (line.tone || 'plain') as PosterTitleTone}];
  const inner = (
    <PosterTitleRuns runs={runs} fontSize={line.fontSize} palette={palette} shadow={line.shadow} />
  );
  return (
    <div style={{position: 'relative', lineHeight: 1.15, marginBottom: 10 * s}}>
      {line.bar ? (
        <TitleSkewBar variant={line.bar} palette={palette} s={s}>
          {inner}
        </TitleSkewBar>
      ) : (
        inner
      )}
      {line.emphasisUnderline ? (
        <div
          style={{
            position: 'absolute',
            left: '50%',
            transform: 'translateX(-50%)',
            bottom: -8 * s,
            width: '38%',
            height: 4 * s,
            background: `linear-gradient(90deg, ${palette.ice}, ${palette.violet})`,
            borderRadius: 2 * s,
            opacity: 0.9,
          }}
        />
      ) : null}
    </div>
  );
};

const Corners: React.FC<{box: Box; color: string; s: number}> = ({box, color, s}) => {
  const length = 36 * s;
  const thick = 4 * s;
  const right = box.left + box.width;
  const bottom = box.top + box.height;
  const bars: React.CSSProperties[] = [
    {left: box.left, top: box.top, width: length, height: thick},
    {left: box.left, top: box.top, width: thick, height: length},
    {left: right - length, top: bottom - thick, width: length, height: thick},
    {left: right - thick, top: bottom - length, width: thick, height: length},
  ];
  return (
    <>
      {bars.map((style, index) => (
        <div key={index} style={{position: 'absolute', backgroundColor: color, ...style}} />
      ))}
    </>
  );
};

export const PosterNewsVideo: React.FC<PosterNewsProps> = ({
  titleLines,
  bodyLines,
  images,
  audioPath,
  bgmVolume = BGM_VOLUME,
  longImageRatio,
  template,
  mediaFontFaces,
}) => {
  const {width, height, fps, durationInFrames} = useVideoConfig();
  useMediaFontFaces(mediaFontFaces);
  const palette = {...DEFAULT_PALETTE, ...(template.palette || {})};
  const rawLayout = template.layout || {};
  const layout: Record<string, number> = {};
  Object.entries(DEFAULT_LAYOUT).forEach(([key, value]) => {
    layout[key] = num(rawLayout[key], value);
  });
  const typo = template.typography || {};
  const s = width / 1080;
  const box: Box = {
    left: (layout.card_left_percent / 100) * width,
    top: (layout.card_top_percent / 100) * height,
    width: ((layout.card_right_percent - layout.card_left_percent) / 100) * width,
    height: ((layout.card_bottom_percent - layout.card_top_percent) / 100) * height,
  };
  const textWidth = (layout.text_width_percent / 100) * width;
  const editorial = images.some((image) => Boolean(image.caption));
  const coverFontId = (editorial ? typo.title_font_id : typo.cover_font_id || typo.title_font_id) as string | undefined;
  const titleFont = fontStyleForId(coverFontId, 'title', mediaFontFaces);
  const bodyFont = fontStyleForId(typo.summary_font_id as string | undefined, 'summary', mediaFontFaces);
  const labelFont = fontStyleForId(typo.label_font_id as string | undefined, 'subtitle', mediaFontFaces);
  const audio = resolveAudio(audioPath);
  const currentFrame = useCurrentFrame();
  let through = 0;
  const active = images.findIndex((clip) => {
    through += Math.max(1, Math.round(clip.duration * fps));
    return currentFrame < through;
  });
  const index = active < 0 ? Math.max(0, images.length - 1) : active;
  const caption = images[index]?.caption;
  const panel = caption?.panel;
  const portrait = template.copy_strategy === 'editorial-v3' && Boolean(panel);
  const motion = template.video?.background_motion;
  const motionEnabled = motion?.enabled !== false;
  const motionCycleSec = Math.max(6, Math.min(60, Number(motion?.cycle_sec) || 14));
  const motionStrength = portrait && motionEnabled ? Math.max(0, Math.min(1, num(motion?.strength ?? 0.8, 0.8))) : 0;
  const motionPhase = (currentFrame / fps / motionCycleSec) * Math.PI * 2;
  const activeFrames = Math.max(1, Math.round((images[index]?.duration ?? 0) * fps));
  const shotProgress = Math.min(1, Math.max(0, (currentFrame - through + activeFrames + 1) / activeFrames));
  const gap = (panel?.top ?? 0) - box.top - box.height;
  let cursor = 0;

  return (
    <AbsoluteFill>
      {portrait ? (
        <>
          <AbsoluteFill style={{
            background: 'radial-gradient(ellipse at 14% 32%, ' + palette.blue_a + '75, transparent 62%), ' +
              'radial-gradient(ellipse at 100% 66%, ' + palette.violet + '6a, transparent 65%), ' + palette.ink,
          }} />
          <AbsoluteFill style={{
            backgroundImage: 'radial-gradient(rgba(218,228,255,0.125) 1px, transparent 2px)',
            backgroundSize: 38 * s + 'px ' + 38 * s + 'px',
          }} />
          {motionStrength > 0 ? (
            <LightWaves width={width} height={height} palette={palette} phase={motionPhase} strength={motionStrength}
              titleTop={titleLines[0]?.top ?? box.top} panelBottom={panel ? panel.top + panel.height : height} />
          ) : null}
          <PortraitHeadline lines={titleLines} font={titleFont} box={box} s={s} palette={palette}
            strength={motionStrength} seconds={currentFrame / fps} />
        </>
      ) : editorial ? (
        <>
          <AbsoluteFill style={{
            background: 'radial-gradient(ellipse at 92% 15%, ' + palette.blue_a + '50, transparent 68%), ' +
              'radial-gradient(ellipse at 0 93%, ' + palette.violet + '35, transparent 58%), ' + palette.ink,
          }} />
          <div style={{
            position: 'absolute', top: height * layout.title_top_percent / 100,
            left: (width - textWidth) / 2, width: textWidth, ...titleFont,
          }}>
            {titleLines.map((line, i) => (
              <div key={i} style={{
                lineHeight: 1.2, whiteSpace: 'nowrap', fontSize: line.fontSize,
                color: toneColor(line.tone || 'plain', palette, true),
              }}>{line.text}</div>
            ))}
          </div>
        </>
      ) : (
        <>
          <Backdrop width={width} height={height} palette={palette} />
          <div style={{
            position: 'absolute', top: (layout.title_top_percent / 100) * height, left: (width - textWidth) / 2,
            width: textWidth, textAlign: 'center', ...titleFont,
          }}>
            {titleLines.map((line, i) => (
              <PosterVideoTitleLine key={i} line={line} palette={palette} s={s} />
            ))}
          </div>
        </>
      )}
      <div
        style={{
          position: 'absolute',
          left: box.left,
          top: box.top,
          width: box.width,
          height: box.height,
          backgroundColor: '#080C16',
          borderRadius: portrait ? 22 * s : 0,
          border: portrait ? undefined : Math.max(1, s) + 'px solid #3C5A96',
          boxSizing: 'border-box',
          overflow: 'hidden',
        }}
      >
        {images.map((clip, index) => {
          const durationInFrames = Math.max(1, Math.round(clip.duration * fps));
          const from = cursor;
          cursor += durationInFrames;
          return (
            <Sequence key={`${clip.path}-${index}`} from={from} durationInFrames={durationInFrames}>
              <ClipView clip={clip} box={box} longRatio={longImageRatio ?? 1.6} portrait={portrait}
                index={index} previous={images[index - 1]} strength={motionStrength} />
            </Sequence>
          );
        })}
      </div>
      {portrait ? (
        <div style={{
          position: 'absolute', ...box, boxSizing: 'border-box', borderRadius: 22 * s,
          border: Math.max(1, 5 * s) + 'px solid ' + palette.violet,
        }}>
          {caption?.archive ? (
            <span style={{
              ...bodyFont, position: 'absolute', bottom: 13 * s, left: 13 * s, width: 136 * s,
              lineHeight: 46 * s + 'px', textAlign: 'center', fontSize: 26 * s, color: 'white',
              backgroundColor: '#0A0F32', borderRadius: 10 * s,
            }}>资料画面</span>
          ) : null}
        </div>
      ) : <Corners box={box} color={palette.ice} s={s} />}
      {motionStrength > 0 && gap >= 18 * s ? (
        <div style={{
          position: 'absolute', left: box.left + 12 * s, width: box.width - 24 * s, height: 6 * s,
          top: box.top + box.height + gap / 2 - 3 * s, display: 'flex', gap: 12 * s,
        }}>
          {images.map((_, i) => (
            <div key={i} style={{flex: 1, background: 'rgba(191,205,255,0.25)', borderRadius: 6 * s, overflow: 'hidden'}}>
              <div style={{
                height: '100%', width: (i < index ? 100 : i === index ? 100 * shotProgress : 0) + '%',
                background: palette.ice, borderRadius: 6 * s,
              }} />
            </div>
          ))}
        </div>
      ) : null}
      <div
        style={{
          position: 'absolute',
          top: (layout.body_top_percent / 100) * height,
          left: (width - textWidth) / 2,
          width: textWidth,
          textAlign: editorial ? 'left' : 'center',
          fontSize: caption?.fontSize ?? num(typo.summary_font_size, 30) * s,
          lineHeight: caption ? 1.36 : String(BODY_LINE_STEP * s) + 'px',
          whiteSpace: editorial ? 'nowrap' : undefined,
          ...bodyFont,
          ...(panel ? {
            left: panel.left, top: panel.top, width: panel.width, height: panel.height,
            backgroundColor: 'rgba(9,22,82,0.44)', borderRadius: 32 * s,
            boxShadow: 'inset 0 0 0 ' + Math.max(1, 2 * s) + 'px rgba(196,210,255,0.42)',
            display: 'flex', flexDirection: 'column', justifyContent: 'center',
            lineHeight: String(caption?.lineHeight) + 'px', boxSizing: 'border-box',
            padding: '0 ' + panel.inset + 'px',
          } as React.CSSProperties : {}),
        }}
      >
        {caption && !panel ? (
          <div style={{height: 36 * s, marginBottom: 30 * s, display: 'flex', alignItems: 'center'}}>
            <span style={{...labelFont, color: palette.ice, width: 132 * s, fontSize: 30 * s}}>
              {String(index + 1).padStart(2, '0')} / {String(images.length).padStart(2, '0')}
            </span>
            {caption.archive ? (
              <span style={{...bodyFont, color: palette.body_text, width: 144 * s, fontSize: 28 * s}}>资料画面</span>
            ) : null}
            {images.map((_, i) => (
              <span key={i} style={{
                marginRight: 10 * s, flex: 1, height: 6 * s, borderRadius: 3 * s,
                background: i === index ? palette.ice : i < index ? palette.blue_b : '#3C5A96',
              }} />
            ))}
          </div>
        ) : null}
        {(caption?.lines ?? bodyLines).map((runs, index) => (
          <div key={index}>
            {runs.map((run, runIndex) => (
              <span key={runIndex} style={{color: toneColor(run.tone, palette, false)}}>
                {run.text}
              </span>
            ))}
          </div>
        ))}
      </div>
      {audio ? (
        <Audio
          src={audio}
          loop
          loopVolumeCurveBehavior="extend"
          volume={(frame) => {
            const fadeFrames = Math.max(1, Math.round(fps * 0.3));
            const fadeStart = Math.max(0, durationInFrames - fadeFrames);
            return bgmVolume * interpolate(
              frame,
              [fadeStart, durationInFrames],
              [1, 0],
              {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'},
            );
          }}
        />
      ) : null}
    </AbsoluteFill>
  );
};
