// effect-library:8
import React from 'react';
import {AbsoluteFill, Audio, Img, OffthreadVideo, Sequence, useCurrentFrame, useVideoConfig} from 'remotion';
import {ANIM_TYPES, computeImageMotion, pickAnimType, type AnimType} from '../lib/classicMotion';
import {fonts} from '../lib/fonts';
import {MediaLayer, resolveMediaSrc} from './MediaLayer';
import {CutawayLayer, cutawayAt, type Cutaway} from './CutawayLayer';
import {useCaptionPage, captionPlate, paletteFor, pictureEntrance, StyledBackdrop, type VideoStyle} from './VideoStyle';

type Visual = {
  type?: string;
  path?: string;
  text?: string;
  value?: string;
};

type Word = {
  text?: string;
  start?: number;
  end?: number;
};

type Clip = {
  id?: string;
  start: number;
  duration: number;
  text?: string;
  caption?: string;
  animation?: string;
  transition_in?: string;
  look?: string;
  hold?: string;
  shine?: boolean;
  number_pop?: boolean;
  words?: Word[];
  visual?: Visual;
  cutaways?: Cutaway[];
  effect?: string;
  effect_headline?: string;
  effect_left?: string;
  effect_right?: string;
  audio_path?: string;
  avatar_path?: string;
};

type TemplateFrame = {
  background?: string;
  title_color?: string;
  summary_size?: number;
};

export type NarratedCutProps = {
  videoStyle?: VideoStyle;
  clips?: Clip[];
  title?: string;
  captions?: string;
  caption_plate?: string;
  template?: TemplateFrame;
  duck?: {db?: number; fade?: number};
  width?: number;
  height?: number;
  fps?: number;
  duration?: number;
  aiDisclosure?: string;
};

const TRANSITION_SEC = 0.42;

const captionFor = (clip: Clip, styled: boolean): string => {
  if (clip.visual?.type === 'card') {
    const card = [clip.visual.text, clip.visual.value].filter(Boolean).join(' ');
    // Legacy card captions mirror the graphic. Keep explicit captions intact.
    if (styled && clip.text && (!clip.caption || clip.caption === card)) return clip.text;
    return clip.caption || card;
  }
  if (clip.caption) {
    return clip.caption;
  }
  return clip.text || '';
};

const motionName = (name: string | undefined, index: number): AnimType => {
  const wanted = (name || '').trim();
  if ((ANIM_TYPES as readonly string[]).includes(wanted)) {
    return wanted as AnimType;
  }
  return pickAnimType(index);
};

const easeOut = (progress: number): number => 1 - (1 - Math.max(0, Math.min(1, progress))) ** 3;

const clipIndexAt = (clips: Clip[], time: number): number => {
  const current = clips.findIndex((item, index) => {
    const end = item.start + item.duration;
    return time >= item.start && (time < end || index === clips.length - 1);
  });
  if (current >= 0) {
    return current;
  }
  return clips.findIndex((item, index) => {
    const next = clips[index + 1];
    return Boolean(next) && time >= item.start + item.duration && time < next.start;
  });
};

const holdTransform = (base: string, local: number, duration: number, hold: string, slotH: number): string => {
  if (local <= 0.4 || hold === 'still' || !hold) {
    return base;
  }
  const progress = Math.min(1, (local - 0.4) / Math.max(0.2, duration - 0.4));
  if (hold === 'push_in') {
    return `${base} scale(${1 + 0.08 * progress})`;
  }
  if (hold === 'drift_up') {
    return `${base} translateY(${-slotH * 0.06 * progress}px)`;
  }
  return base;
};

const transitionStyle = (name: string, progress: number, incoming: boolean): React.CSSProperties => {
  const eased = easeOut(progress);
  if (name === 'fade') {
    return {opacity: incoming ? eased : 1 - eased};
  }
  if (name === 'slide') {
    const shift = incoming ? (1 - eased) * 100 : -eased * 28;
    return {transform: `translateX(${shift}%)`};
  }
  if (name === 'wipe') {
    const hidden = incoming ? (1 - eased) * 100 : eased * 100;
    return {clipPath: incoming ? `inset(0 ${hidden}% 0 0)` : `inset(0 0 0 ${hidden}%)`};
  }
  return {};
};

const WordLine: React.FC<{words: Word[]; local: number; fallback: string; capacity?: number}> = ({
  words, local, fallback, capacity,
}) => {
  const spoken = words.filter((word) => (word.text || '').trim() &&
    (!capacity || (word.end || 0) > (word.start || 0)));
  if (spoken.length === 0) {
    return <>{fallback}</>;
  }
  let active = spoken.findIndex((word) => local >= (word.start || 0) && local < (word.end || 0) + 0.04);
  if (active < 0) {
    active = spoken.filter((word) => (word.start || 0) <= local).length - 1;
  }
  const center = Math.max(0, active);
  let offset = Math.max(0, center - 3), end = center + 5;
  if (capacity) {
    // Allow for the highlighted word's scaling and the gap after each token.
    const cost = (i: number) => Array.from(spoken[i].text || '').length + .25;
    let remaining = capacity - cost(center);
    if (remaining < 0) return <>{fallback}</>;
    offset = center;
    end = center + 1;
    while (offset > 0 && center - offset < 3 && cost(offset - 1) <= remaining / 2) {
      remaining -= cost(--offset);
    }
    while (end < spoken.length && end - center < 5 && cost(end) <= remaining) remaining -= cost(end++);
  }
  const windowed = spoken.slice(offset, end);
  return (
    <>
      {windowed.map((word, index) => {
        const on = offset + index === center && center >= 0;
        return (
          <span
            key={`${word.start}-${index}`}
            style={{
              color: on ? '#FFE14A' : '#FFFFFF',
              marginRight: 8,
              display: 'inline-block',
              transform: on ? 'scale(1.08)' : 'scale(1)',
            }}
          >
            {word.text}
          </span>
        );
      })}
    </>
  );
};

export const NarratedCut: React.FC<NarratedCutProps> = ({
  clips = [],
  title = '',
  captions = 'sentence',
  caption_plate = '',
  videoStyle,
  template,
  aiDisclosure = '',
}) => {
  const frame = useCurrentFrame();
  const {fps, width, height} = useVideoConfig();
  const time = frame / Math.max(fps, 1);
  const clipIndex = clipIndexAt(clips, time);
  const clip = clipIndex >= 0 ? clips[clipIndex] : undefined;
  const previous = clipIndex > 0 ? clips[clipIndex - 1] : undefined;
  const local = clip ? Math.max(0, time - clip.start) : 0;
  const palette = paletteFor(videoStyle);
  const shot = cutawayAt(clip?.cutaways, frame);
  const entrance = pictureEntrance(videoStyle, shot ? (frame - shot.from_frame) / fps : local);
  const titleBottom = height * 0.22;
  const motionFrame = clip?.visual?.type === 'motion' && Boolean(clip.visual.path);
  const summaryTop = height * 0.82;
  const slotTop = (title ? height * 0.2 : titleBottom) + 20;
  const slotBottom = (palette ? height * .775 : summaryTop) - 20;
  const slotW = Math.max(120, palette ? width * .9 : width - 40);
  const slotH = Math.max(120, slotBottom - slotTop);
  const summarySize = template?.summary_size || 44;
  const transition = videoStyle?.transition === 'soft' ? '' : (clip?.transition_in || '').trim();
  const crossing = Boolean(previous && transition && transition !== 'none' && local < TRANSITION_SEC);
  const progress = crossing ? local / TRANSITION_SEC : 1;

  const rise = (at: number): number => {
  const progress = Math.min(1, Math.max(0, at) / 0.35);
  return 1 - (1 - progress) ** 3;
};

const frameFor = (item: Clip, index: number, at: number, boxW = slotW, boxH = slotH) => {
    const anim = motionName(item.animation, Math.max(index, 0));
    const motion = computeImageMotion(at, item.duration || 1, anim, boxW, boxH);
    const transform = holdTransform(motion.transform, at, item.duration || 1, item.hold || '', boxH);
    const glow = item.look === 'glow' ? 'drop-shadow(0 0 28px rgba(90, 180, 255, 0.9))' : undefined;
    const picture = item.visual?.type === 'image' && item.visual.path
      ? (
        <div style={{position: 'relative', width: boxW, height: boxH, display: 'flex', alignItems: 'center', justifyContent: 'center'}}>
          <MediaLayer
            src={item.visual.path}
            width={boxW}
            height={boxH}
            objectFit="contain"
            style={{
              maxWidth: boxW,
              maxHeight: boxH,
              margin: '0 auto',
              display: 'block',
              opacity: motion.opacity,
              transform,
              transformOrigin: 'center center',
              clipPath: motion.clipPath,
              filter: glow,
            }}
          />
          {item.look === 'vignette' ? (
            <div style={{position: 'absolute', inset: 0, pointerEvents: 'none', background: 'radial-gradient(ellipse at center, transparent 42%, rgba(0,0,0,0.72) 100%)'}} />
          ) : null}
          {item.look === 'grain' ? (
            <div style={{position: 'absolute', inset: 0, pointerEvents: 'none', opacity: 0.28, backgroundImage: 'radial-gradient(rgba(255,255,255,0.55) 0.6px, transparent 0.7px)', backgroundSize: '4px 4px'}} />
          ) : null}
          {item.shine && at < 0.85 ? (
            <div style={{
              position: 'absolute',
              top: '-10%',
              bottom: '-10%',
              width: '28%',
              left: `${-30 + (at / 0.85) * 150}%`,
              pointerEvents: 'none',
              background: 'linear-gradient(100deg, transparent, rgba(255,255,255,0.45), transparent)',
              transform: 'skewX(-18deg)',
            }}
            />
          ) : null}
        </div>
      )
      : item.visual?.type === 'avatar' && item.avatar_path
        ? (
          <OffthreadVideo
            src={resolveMediaSrc(item.avatar_path)}
            style={{width: '100%', height: '100%', objectFit: 'contain'}}
          />
        )
        : (
          <div style={{color: '#fff', textAlign: 'center', fontFamily: fonts.notoSansSc}}>
            <div style={{fontSize: 64}}>{item.visual?.text}</div>
            <div style={{fontSize: 88, marginTop: 24}}>
              <span style={{
                display: 'inline-block',
                opacity: item.number_pop ? Math.min(1, at / 0.12) : 1,
                transform: item.number_pop
                  ? `translateY(${(1 - Math.min(1, 1 - Math.exp(-7 * at) * Math.cos(Math.min(at, 0.55) * 9))) * 52}px)`
                  : undefined,
              }}
              >
                {item.visual?.value}
              </span>
            </div>
          </div>
        );
    const effect = item.effect || 'image_entrance';
    const shown = rise(at);
    if (effect === 'kinetic_title') {
      const word = (item.effect_headline || item.text || '').slice(0, 6);
      return (
        <div style={{position: 'relative', width: boxW, height: boxH}}>
          <div style={{position: 'absolute', inset: 0, opacity: 0.28}}>{picture}</div>
          <div style={{
            position: 'absolute',
            inset: 0,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            color: '#FFE14A',
            fontFamily: fonts.notoSansSc,
            fontWeight: 700,
            fontSize: 108,
            lineHeight: 1.1,
            textAlign: 'center',
            opacity: shown,
            transform: `scale(${0.86 + 0.14 * shown})`,
          }}
          >
            {word}
          </div>
        </div>
      );
    }
    if (effect === 'magazine_split') {
      const column = Math.round(boxW * 0.58);
      return (
        <div style={{display: 'flex', width: boxW, height: boxH, gap: 24, alignItems: 'center'}}>
          <div style={{
            width: '36%',
            color: '#FFFFFF',
            fontFamily: fonts.notoSansSc,
            fontWeight: 700,
            fontSize: 58,
            lineHeight: 1.25,
            opacity: shown,
          }}
          >
            {item.effect_headline || item.text}
          </div>
          <div style={{width: column, height: boxH, overflow: 'hidden'}}>
            {frameFor({...item, effect: 'image_entrance'}, index, at, column, boxH)}
          </div>
        </div>
      );
    }
    if (effect === 'paper_compare') {
      const card = (text: string, tilt: number) => (
        <div style={{
          flex: 1,
          background: '#F4EFE4',
          color: '#1C1915',
          borderRadius: 18,
          padding: '28px 24px',
          fontFamily: fonts.notoSansSc,
          fontSize: 40,
          fontWeight: 700,
          lineHeight: 1.35,
          opacity: shown,
          transform: `rotate(${tilt}deg) translateY(${(1 - shown) * 36}px)`,
        }}
        >
          {text}
        </div>
      );
      return (
        <div style={{display: 'flex', width: boxW, height: Math.round(boxH * 0.62), gap: 28}}>
          {card(item.effect_left || '一方', -2)}
          {card(item.effect_right || '另一方', 2)}
        </div>
      );
    }
    if (effect === 'blur_reveal') {
      const radius = (1 - shown) * 16;
      return (
        <div style={{width: boxW, height: boxH, filter: `blur(${radius}px)`, opacity: 0.4 + 0.6 * shown}}>
          {picture}
        </div>
      );
    }
    if (effect === 'iris_open') {
      const radius = 8 + shown * 72;
      return (
        <div style={{width: boxW, height: boxH, clipPath: `circle(${radius}% at 50% 50%)`}}>
          {picture}
        </div>
      );
    }
    if (effect === 'light_leak') {
      const travel = Math.min(1, at / 0.8);
      return (
        <div style={{position: 'relative', width: boxW, height: boxH}}>
          {picture}
          <div style={{
            position: 'absolute',
            top: '-15%',
            bottom: '-15%',
            width: '34%',
            left: `${-40 + travel * 160}%`,
            background: 'linear-gradient(100deg, transparent, rgba(255, 186, 92, 0.55), rgba(255, 244, 214, 0.28), transparent)',
            transform: 'skewX(-16deg)',
            pointerEvents: 'none',
          }}
          />
        </div>
      );
    }
    if (effect === 'flash_cut') {
      const flash = at < 0.14 ? 1 - at / 0.14 : 0;
      return (
        <div style={{position: 'relative', width: boxW, height: boxH}}>
          {picture}
          {flash > 0 ? (
            <div style={{position: 'absolute', inset: 0, background: '#FFFFFF', opacity: flash}} />
          ) : null}
        </div>
      );
    }
    if (effect === 'scanline') {
      return (
        <div style={{position: 'relative', width: boxW, height: boxH}}>
          {picture}
          <div style={{
            position: 'absolute',
            inset: 0,
            pointerEvents: 'none',
            backgroundImage: 'repeating-linear-gradient(to bottom, rgba(0,0,0,0.28) 0px, rgba(0,0,0,0.28) 2px, transparent 3px, transparent 6px)',
          }}
          />
        </div>
      );
    }
    if (effect === 'duotone') {
      return (
        <div style={{position: 'relative', width: boxW, height: boxH}}>
          <div style={{filter: 'grayscale(1) contrast(1.15)'}}>{picture}</div>
          <div style={{
            position: 'absolute',
            inset: 0,
            pointerEvents: 'none',
            background: 'linear-gradient(160deg, rgba(22, 74, 168, 0.55), rgba(232, 146, 42, 0.42))',
            mixBlendMode: 'color',
          }}
          />
        </div>
      );
    }
    if (effect === 'lower_third') {
      return (
        <div style={{position: 'relative', width: boxW, height: boxH}}>
          {picture}
          <div style={{
            position: 'absolute',
            left: 24,
            right: 24,
            bottom: 28,
            padding: '16px 22px',
            background: 'rgba(8, 12, 18, 0.82)',
            color: '#FFFFFF',
            fontFamily: fonts.notoSansSc,
            fontWeight: 700,
            fontSize: 42,
            lineHeight: 1.25,
            opacity: shown,
            transform: `translateY(${(1 - shown) * 24}px)`,
          }}
          >
            {item.effect_headline || item.text}
          </div>
        </div>
      );
    }
    if (effect === 'stagger_title') {
      const word = (item.effect_headline || item.text || '').slice(0, 8);
      return (
        <div style={{position: 'relative', width: boxW, height: boxH}}>
          <div style={{position: 'absolute', inset: 0, opacity: 0.3}}>{picture}</div>
          <div style={{
            position: 'absolute',
            inset: 0,
            display: 'flex',
            alignItems: 'center',
            justifyContent: 'center',
            gap: 8,
            color: '#FFFFFF',
            fontFamily: fonts.notoSansSc,
            fontWeight: 700,
            fontSize: 92,
          }}
          >
            {Array.from(word).map((glyph, glyphIndex) => {
              const start = glyphIndex * 0.06;
              const local = Math.min(1, Math.max(0, (at - start) / 0.22));
              const eased = 1 - (1 - local) ** 3;
              return (
                <span key={`${glyph}-${glyphIndex}`} style={{
                  display: 'inline-block',
                  opacity: eased,
                  transform: `translateY(${(1 - eased) * 28}px)`,
                }}
                >
                  {glyph}
                </span>
              );
            })}
          </div>
        </div>
      );
    }
    if (effect === 'wipe_reveal') {
      return (
        <div style={{width: boxW, height: boxH, clipPath: `inset(0 ${(1 - shown) * 100}% 0 0)`}}>
          {picture}
        </div>
      );
    }
    if (effect === 'clock_wipe') {
      const angle = shown * 360;
      const mask = `conic-gradient(from -90deg, #000 ${angle}deg, transparent ${angle}deg)`;
      return (
        <div style={{width: boxW, height: boxH, WebkitMaskImage: mask, maskImage: mask}}>
          {picture}
        </div>
      );
    }
    if (effect === 'zoom_punch') {
      return (
        <div style={{width: boxW, height: boxH, transform: `scale(${1.22 - shown * 0.22})`}}>
          {picture}
        </div>
      );
    }
    if (effect === 'flip_in') {
      return (
        <div style={{
          width: boxW,
          height: boxH,
          opacity: shown,
          transform: `perspective(900px) rotateY(${(1 - shown) * 88}deg)`,
        }}
        >
          {picture}
        </div>
      );
    }
    if (effect === 'blinds') {
      const open = Math.max(0.4, shown * 7);
      const mask = `repeating-linear-gradient(to bottom, #000 0px, #000 ${open}px, transparent ${open}px, transparent 7px)`;
      return (
        <div style={{width: boxW, height: boxH, WebkitMaskImage: mask, maskImage: mask}}>
          {picture}
        </div>
      );
    }
    if (effect === 'film_burn') {
      const heat = 1 - shown;
      return (
        <div style={{position: 'relative', width: boxW, height: boxH}}>
          {picture}
          <div style={{
            position: 'absolute',
            inset: 0,
            pointerEvents: 'none',
            opacity: heat,
            background: 'radial-gradient(ellipse at center, transparent 42%, rgba(255, 92, 24, 0.72) 78%, rgba(40, 8, 0, 0.85) 100%)',
          }}
          />
        </div>
      );
    }
    if (effect === 'halftone') {
      return (
        <div style={{position: 'relative', width: boxW, height: boxH}}>
          {picture}
          <div style={{
            position: 'absolute',
            inset: 0,
            pointerEvents: 'none',
            opacity: 0.45,
            backgroundImage: 'radial-gradient(rgba(8, 12, 18, 0.85) 1.1px, transparent 1.4px)',
            backgroundSize: '7px 7px',
          }}
          />
        </div>
      );
    }
    if (effect === 'quote_card') {
      return (
        <div style={{position: 'relative', width: boxW, height: boxH}}>
          <div style={{position: 'absolute', inset: 0, opacity: 0.28}}>{picture}</div>
          <div style={{
            position: 'absolute',
            left: 36,
            right: 36,
            top: '18%',
            color: '#FFFFFF',
            fontFamily: fonts.notoSansSc,
            fontWeight: 700,
            fontSize: 52,
            lineHeight: 1.35,
            opacity: shown,
            transform: `translateY(${(1 - shown) * 20}px)`,
          }}
          >
            <div style={{fontSize: 88, lineHeight: 0.8, color: '#FFE14A'}}>“</div>
            {item.effect_headline || item.text}
          </div>
        </div>
      );
    }
    return picture;
  };

  const shownCaption = captions === 'off' ? '' : clip ? captionFor(clip, Boolean(videoStyle)) : '';
  const captionWidth = width * .84 - 44;
  const page = useCaptionPage(videoStyle ? shownCaption : '', local / (clip?.duration || 1), captionWidth,
    Math.min(height * .035, Math.max(summarySize, width * (videoStyle?.caption === 'large' ? .059 : .047))));

  return (
    <AbsoluteFill style={{backgroundColor: '#070B10'}}>
      {palette ? <StyledBackdrop palette={palette} index={clipIndex} count={clips.length} /> : template?.background ? (
        <Img src={resolveMediaSrc(template.background)} style={{width: '100%', height: '100%', objectFit: 'cover'}} />
      ) : null}
      {motionFrame ? (
        <OffthreadVideo
          src={resolveMediaSrc(clip?.visual?.path || '')}
          muted
          style={{width: '100%', height: '100%', objectFit: 'cover'}}
        />
      ) : null}
      {title && !motionFrame ? (
        <div style={{
          position: 'absolute',
          left: '8%',
          right: '8%',
          top: '6%',
          color: template?.title_color || '#FFFFFF',
          fontFamily: fonts.notoSansSc,
          fontWeight: 700,
          fontSize: 64,
          lineHeight: 1.2,
          textShadow: '0 2px 8px rgba(0,0,0,0.45)',
          ...(palette ? {
            color: palette.ink, textShadow: 'none', top: '4%', left: '5%', right: '5%',
            textWrap: 'balance',
            fontSize: Math.min(width * .071, height * .041, width * 2.45 / Math.max(1, Array.from(title).length)),
            borderLeft: `10px solid ${palette.accent}`, paddingLeft: 26, overflowWrap: 'anywhere',
          } : {}),
        }}
        >
          {title}
        </div>
      ) : null}
      {!motionFrame ? <div style={{
        position: 'absolute',
        left: (width - slotW) / 2,
        width: slotW,
        top: slotTop,
        height: slotH,
        overflow: 'hidden',
        ...(palette ? {background: '#0B1624', borderRadius: palette.radius,
          boxShadow: '0 18px 44px rgba(0,0,0,.18)'} : {}),
      }}
      >
        {crossing && previous ? (
          <div style={{position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', ...transitionStyle(transition, progress, false)}}>
            <CutawayLayer shot={cutawayAt(previous.cutaways, frame)} frame={frame}>
              {frameFor(previous, clipIndex - 1, previous.duration || 1)}
            </CutawayLayer>
          </div>
        ) : null}
        {clip ? (
          <div style={{position: 'absolute', inset: 0, display: 'flex', alignItems: 'center', justifyContent: 'center', ...(crossing ? transitionStyle(transition, progress, true) : entrance)}}>
            <CutawayLayer shot={shot} frame={frame}>
              {frameFor(clip, clipIndex, local)}
            </CutawayLayer>
          </div>
        ) : null}
      </div> : null}
      {clips.map((item, index) => {
        const from = Math.round((item.start || 0) * fps);
        const durationInFrames = Math.max(1, Math.round((item.duration || 0) * fps));
        return (
          <Sequence key={item.id || String(index)} from={from} durationInFrames={durationInFrames}>
            {item.audio_path ? <Audio src={resolveMediaSrc(item.audio_path)} /> : null}
          </Sequence>
        );
      })}
      {aiDisclosure ? (
        <div style={{
          position: 'absolute',
          left: 28,
          bottom: 28,
          color: palette && !motionFrame ? palette.ink : 'rgba(255,255,255,0.85)',
          fontSize: 22,
          fontFamily: fonts.notoSansSc,
        }}
        >
          {aiDisclosure}
        </div>
      ) : null}
      {shownCaption && !motionFrame ? (
        <div data-video-caption="" style={{
          position: 'absolute',
          left: '8%',
          right: '8%',
          bottom: height * 0.08,
          color: '#FFFFFF',
          fontFamily: fonts.notoSansSc,
          fontSize: summarySize,
          lineHeight: 1.35,
          textAlign: 'center',
          textShadow: '0 2px 8px rgba(0,0,0,0.5)',
          background: caption_plate === 'bar' ? 'rgba(0,0,0,0.55)' : undefined,
          borderRadius: caption_plate === 'bar' ? 16 : undefined,
          padding: caption_plate === 'bar' ? '12px 18px' : undefined,
          ...(videoStyle ? {
            bottom: height * .092, fontSize: page.size, padding: '14px 20px',
            whiteSpace: 'pre', fontWeight: 700, ...captionPlate(palette),
            ...(captions === 'words' && palette ? {background: '#112333', color: '#FFFFFF'} : {}),
          } : {}),
        }}
        >
          {captions === 'words' && clip ? (
            <WordLine words={clip.words || []} local={local} fallback={videoStyle ? page.text : shownCaption}
              capacity={videoStyle ? captionWidth / (page.size * 1.1) : undefined} />
          ) : videoStyle ? page.text : shownCaption}
        </div>
      ) : null}
    </AbsoluteFill>
  );
};

export const narratedCutMetadata = ({props}: {props: NarratedCutProps}) => {
  const fps = props.fps || 24;
  const fromClips = (props.clips || []).reduce((sum, clip) => Math.max(sum, (clip.start || 0) + (clip.duration || 0)), 0);
  const duration = props.duration || fromClips;
  return {
    durationInFrames: Math.max(1, Math.round(duration * fps)),
    fps,
    width: props.width || 1080,
    height: props.height || 1920,
  };
};
