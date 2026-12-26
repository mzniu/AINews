import React, {useMemo} from 'react';
import {AbsoluteFill, Audio, Easing, Freeze, Img, OffthreadVideo, Sequence, interpolate, useCurrentFrame, useVideoConfig} from 'remotion';
import {fonts} from '../lib/fonts';
import {DigitalNewsMotion, type DigitalNewsMotionData} from './DigitalNewsMotion';
import {MediaLayer, resolveMediaSrc} from './MediaLayer';
import {CutawayLayer, cutawayAt, type Cutaway} from './CutawayLayer';
import {useCaptionPage, captionPlate, paletteFor, pictureEntrance, StyledBackdrop, type VideoStyle} from './VideoStyle';

type DigitalVisual = {
  type?: string;
  path?: string;
  text?: string;
  value?: string;
  source_label?: string;
  source_url?: string;
  source_width?: number;
  source_height?: number;
  duration?: number;
  motion?: DigitalNewsMotionData;
  crop?: {x: number; y: number; width: number; height: number};
};

type DigitalClip = {
  id?: string;
  start: number;
  duration: number;
  text?: string;
  caption?: string;
  chapter?: string;
  kind?: string;
  on_camera?: boolean;
  audio_path?: string;
  avatar_path?: string;
  avatar_start?: number;
  visual?: DigitalVisual;
  cutaways?: Cutaway[];
};

export type DigitalHumanNewsProps = {
  videoStyle?: VideoStyle;
  clips?: DigitalClip[];
  title?: string;
  titleLines?: string[];
  series?: string;
  presenter?: string;
  template?: {background?: string};
  width?: number;
  height?: number;
  fps?: number;
  duration?: number;
  playbackRate?: number;
  avatar_path?: string;
  narration_path?: string;
  aiDisclosure?: string;
  bgm_path?: string;
  bgm_volume_curve?: {frames?: number[]; volumes?: number[]};
};

const chapterLabel: Record<string, string> = {
  opening: '开场',
  fact: '事实',
  evidence: '证据',
  interpretation: '解读',
  impact: '影响',
  ending: '结尾',
};

const currentClip = (clips: DigitalClip[], time: number): DigitalClip | undefined => {
  if (!clips.length) return undefined;
  let previousClip = clips[0];
  for (const item of clips) {
    if (time < item.start) return previousClip;
    if (time < item.start + item.duration) return item;
    previousClip = item;
  }
  return previousClip;
};

const captionFor = (clip?: DigitalClip): string => {
  return clip?.caption || clip?.text || '';
};

const headlineFor = (value: string): string => {
  const explicitLines = value.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  if (explicitLines.length >= 3) return explicitLines.slice(0, 3).join('\n');

  const text = value.trim().replace(/[ \t]+/g, ' ');
  const characters = Array.from(text);
  if (characters.length <= 3) return characters.join('\n');

  const punctuation = new Set([' ', '，', '、', '。', '？', '！', '：', '；', ',']);
  const chooseBreak = (from: number, target: number, to: number): number => {
    for (let distance = 0; distance <= to - from; distance += 1) {
      const left = target - distance;
      const right = target + distance;
      if (left > from && punctuation.has(characters[left])) return left + 1;
      if (right < to && punctuation.has(characters[right])) return right + 1;
    }
    return target;
  };

  const firstTarget = Math.ceil(characters.length / 3);
  const firstBreak = chooseBreak(0, firstTarget, characters.length - 2);
  const secondTarget = firstBreak + Math.ceil((characters.length - firstBreak) / 2);
  const secondBreak = chooseBreak(firstBreak, secondTarget, characters.length - 1);
  return [
    characters.slice(0, firstBreak).join('').trim(),
    characters.slice(firstBreak, secondBreak).join('').trim(),
    characters.slice(secondBreak).join('').trim(),
  ].join('\n');
};

const measureHeadline = (lines: string[], boxWidth: number): number[] => {
  const canvas = typeof document === 'undefined' ? null : document.createElement('canvas').getContext('2d');
  return lines.map((line, index) => {
    const ideal = index === 1 ? 96 : 82;
    if (!canvas) return Math.min(ideal, Math.floor(boxWidth / Math.max(1, Array.from(line).length)));
    canvas.font = `850 ${ideal}px ${fonts.notoSansSc}`;
    const textWidth = canvas.measureText(line).width;
    return Math.min(ideal, Math.floor(ideal * boxWidth / Math.max(1, textWidth)));
  });
};

const evidenceFor = (visual: DigitalVisual, width: number, height: number): React.ReactNode => {
  if (visual.type === 'image' && visual.path) {
    const crop = visual.crop || {x: 0, y: 0, width: 1, height: 1};
    const cropIsValid = [crop.x, crop.y, crop.width, crop.height].every(Number.isFinite)
      && crop.x >= 0
      && crop.y >= 0
      && crop.width > 0
      && crop.height > 0
      && crop.x + crop.width <= 1
      && crop.y + crop.height <= 1;
    const sourceWidth = Number(visual.source_width);
    const sourceHeight = Number(visual.source_height);
    if (cropIsValid && sourceWidth > 0 && sourceHeight > 0) {
      const scale = Math.min(
        width / (sourceWidth * crop.width),
        height / (sourceHeight * crop.height),
      );
      const cropWidth = sourceWidth * crop.width * scale;
      const cropHeight = sourceHeight * crop.height * scale;
      const imageWidth = sourceWidth * scale;
      const imageHeight = sourceHeight * scale;
      return (
        <div style={{position: 'relative', width, height, overflow: 'hidden'}}>
          <div style={{
            position: 'absolute',
            left: (width - cropWidth) / 2,
            top: (height - cropHeight) / 2,
            width: cropWidth,
            height: cropHeight,
            overflow: 'hidden',
          }}>
            <Img src={resolveMediaSrc(visual.path)} style={{
              position: 'absolute',
              left: -crop.x * imageWidth,
              top: -crop.y * imageHeight,
              width: imageWidth,
              height: imageHeight,
            }} />
          </div>
        </div>
      );
    }
    return <MediaLayer src={visual.path} width={width} height={height} objectFit="contain" />;
  }
  return null;
};

const ShotVisual: React.FC<{clip: DigitalClip; frame: number; fps: number; width: number; height: number}> = ({
  clip, frame, fps, width, height,
}) => {
  const visual = clip.visual || {};
  const startFrame = Math.round(clip.start * fps);
  if (visual.type === 'image') return evidenceFor(visual, width, height);
  if (visual.type === 'motion' && visual.path) {
    const lastFrame = Math.max(0, Math.floor((visual.duration || clip.duration) * fps) - 1);
    return <Sequence from={startFrame} layout="none">
      <Freeze frame={lastFrame} active={frame - startFrame >= lastFrame}>
        <OffthreadVideo src={resolveMediaSrc(visual.path)} muted style={{width, height, objectFit: 'contain'}} />
      </Freeze>
    </Sequence>;
  }
  return <DigitalNewsMotion data={visual.motion || {label: visual.text || clip.text || ''}}
    chapter={clip.chapter || ''} frame={Math.max(0, frame - startFrame)} fps={fps} />;
};

const PresenterWindow: React.FC<{
  accent?: string;
  path: string; startFrame?: number; playbackRate: number; size: number; right: number; bottom: number;
}> = ({path, startFrame = 0, playbackRate, size, right, bottom, accent}) => (
  <div data-digital-news-avatar style={{
    position: 'absolute', right, bottom, width: size, height: size, borderRadius: '50%', overflow: 'hidden',
    border: '7px solid #78E9FF', boxSizing: 'border-box', background: '#17224B',
    boxShadow: '0 0 0 5px rgba(109, 91, 255, 0.52), 0 0 38px rgba(71, 201, 255, 0.52), 0 14px 42px rgba(0,0,0,0.58)',
    ...(accent ? {borderColor: accent, boxShadow: '0 14px 42px rgba(0,0,0,.25)'} : {}),
  }}>
    <OffthreadVideo src={resolveMediaSrc(path)} startFrom={startFrame} playbackRate={playbackRate} muted
      style={{width: '100%', height: '100%', objectFit: 'cover', objectPosition: '50% 42%',
        transform: 'scale(1.4)', transformOrigin: '50% 40%'}} />
  </div>
);

const PosterInspiredBackdrop: React.FC<{width: number; height: number; frame: number; fps: number}> = ({
  width,
  height,
  frame,
  fps,
}) => {
  const step = 40 * width / 1080;
  const seconds = frame / Math.max(1, fps);
  const drift = (seconds * 9) % step;
  const phase = (seconds / 10) * Math.PI * 2;
  const pulse = 0.72 + Math.sin(phase) * 0.13;
  const wavePath = (baseY: number, direction: number, offset: number) => Array.from({length: 65}, (_, index) => {
    const progress = index / 64;
    const wave = Math.sin(progress * Math.PI * 2.4 + phase * direction + offset) * height * 0.014
      + Math.sin(progress * Math.PI * 6 - phase * 1.2 + offset) * height * 0.006
      + Math.cos(progress * Math.PI * 10 + phase * 0.7 - offset) * height * 0.0025;
    return `${index === 0 ? 'M' : 'L'} ${progress * width} ${baseY + wave}`;
  }).join(' ');
  const lightPoints = Array.from({length: 8}, (_, index) => ({
    x: ((index * 0.173 + seconds * (index % 2 ? 0.019 : -0.014) + 1) % 1) * width,
    y: height * (0.08 + (index % 4) * 0.28) + Math.sin(phase + index) * height * 0.018,
    radius: width * (0.002 + (index % 3) * 0.0008),
  }));

  return (
    <AbsoluteFill style={{backgroundColor: '#060912', overflow: 'hidden'}}>
      <AbsoluteFill style={{
        background: 'radial-gradient(ellipse at 14% 8%, rgba(46, 64, 255, 0.33), transparent 38%), '
          + 'radial-gradient(ellipse at 92% 70%, rgba(124, 92, 255, 0.23), transparent 40%), '
          + 'radial-gradient(ellipse at 42% 96%, rgba(30, 140, 255, 0.12), transparent 34%)',
      }} />
      <AbsoluteFill style={{
        opacity: pulse,
        backgroundImage: 'radial-gradient(rgba(218,228,255,0.32) 1.8px, transparent 2.7px), '
          + 'linear-gradient(rgba(120,160,255,0.075) 1px, transparent 1px), '
          + 'linear-gradient(90deg, rgba(120,160,255,0.075) 1px, transparent 1px)',
        backgroundSize: `${step}px ${step}px`,
        backgroundPosition: `${-drift}px ${-drift}px, ${-drift}px 0, 0 ${-drift}px`,
      }} />
      <svg width={width} height={height} style={{position: 'absolute', inset: 0, overflow: 'hidden'}}>
        <defs>
          <linearGradient id="digitalPosterSweep" x1="0" y1="0" x2={width} y2="0" gradientUnits="userSpaceOnUse">
            <stop offset="0" stopColor="#2E40FF" />
            <stop offset="0.54" stopColor="#5CE1FF" />
            <stop offset="1" stopColor="#7C5CFF" />
          </linearGradient>
          <filter id="digitalPosterGlow" x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur stdDeviation={width * 0.012} />
          </filter>
        </defs>
        <polygon points={`0,${height * 0.12} ${width * 0.22},0 ${width * 0.29},0 0,${height * 0.17}`}
          fill="url(#digitalPosterSweep)" opacity={0.33} filter="url(#digitalPosterGlow)" />
        <polygon points={`${width},${height * 0.82} ${width * 0.76},${height} ${width * 0.69},${height} ${width},${height * 0.87}`}
          fill="url(#digitalPosterSweep)" opacity={0.36} filter="url(#digitalPosterGlow)" />
        {[0.07, 0.16, 0.73, 0.84, 0.95].map((position, index) => {
          const direction = index % 2 ? -1 : 1;
          const path = wavePath(height * position, direction, index * 1.07);
          return <g key={position}>
            <path d={path} fill="none" stroke="url(#digitalPosterSweep)" strokeWidth={height * 0.012} opacity={0.12 * pulse} filter="url(#digitalPosterGlow)" />
            <path d={path} fill="none" stroke="url(#digitalPosterSweep)" strokeWidth={height * 0.0024} opacity={0.64 * pulse} />
            <path d={path} fill="none" stroke={index % 2 ? '#7C5CFF' : '#5CE1FF'} strokeWidth={height * 0.0009} opacity={0.88 * pulse} />
          </g>;
        })}
        {lightPoints.map((point, index) => (
          <g key={index} opacity={0.5 + 0.35 * Math.sin(phase + index * 1.4)}>
            <circle cx={point.x} cy={point.y} r={point.radius * 3.2} fill="#63DCFF" opacity={0.2} filter="url(#digitalPosterGlow)" />
            <circle cx={point.x} cy={point.y} r={point.radius} fill="#B8F5FF" />
          </g>
        ))}
        <polygon
          points={`${((seconds * 0.15) % 1.3 - 0.15) * width},0 ${((seconds * 0.15) % 1.3 + 0.04) * width},0 ${((seconds * 0.15) % 1.3 - 0.18) * width},${height} ${((seconds * 0.15) % 1.3 - 0.37) * width},${height}`}
          fill="url(#digitalPosterSweep)"
          opacity={0.09}
        />
      </svg>
      <AbsoluteFill style={{background: 'radial-gradient(ellipse at center, transparent 58%, rgba(0,0,0,0.52) 100%)'}} />
    </AbsoluteFill>
  );
};

export const DigitalHumanNews: React.FC<DigitalHumanNewsProps> = ({
  clips = [],
  title = '',
  titleLines = [],
  series = 'AI 快讯',
  presenter = 'AINews 主播',
  template,
  playbackRate = 1.15,
  avatar_path = '',
  narration_path = '',
  aiDisclosure = '',
  bgm_path = '',
  bgm_volume_curve,
  videoStyle,
}) => {
  const frame = useCurrentFrame();
  const {fps, width, height} = useVideoConfig();
  const time = frame / Math.max(1, fps);
  const clip = currentClip(clips, time);
  const evidenceHeight = height * 0.375;
  const avatarSize = Math.round(width * 0.3);
  const safeRight = width * 0.12;
  const avatarRight = width * 0.06;
  const avatarBottom = height * 0.055;
  const titleProgress = interpolate(frame, [0, 18], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: Easing.out(Easing.cubic),
  });
  const titleSweep = interpolate(frame, [5, 34], [-46, 146], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
  });
  const shownCaption = captionFor(clip);
  const shot = cutawayAt(clip?.cutaways, frame);
  const palette = paletteFor(videoStyle);
  const local = time - (clip?.start || 0);
  const entrance = clip?.chapter === 'evidence' ? {} :
    pictureEntrance(videoStyle, shot ? (frame - shot.from_frame) / fps : local);
  const page = useCaptionPage(videoStyle ? shownCaption : '', local / (clip?.duration || 1), width - safeRight - 114,
    Math.max(1, Math.min((height * .105 - 36) / 2.48, videoStyle?.caption === 'large' ? 62 : 52)));
  const shown = shot && shot.visual.type !== 'base' ? shot.visual : clip?.visual;
  const sourceLabel = shown?.type === 'image' ? shown.source_label?.trim() || '' : '';
  const visibleTitleLines = useMemo(() => titleLines.length >= 3
    ? titleLines.slice(0, 3)
    : headlineFor(title).split('\n'), [titleLines, title]);
  const titleSizes = useMemo(() => measureHeadline(visibleTitleLines, width - safeRight - 112),
    [visibleTitleLines, width, safeRight]);
  const legacyAvatar = clip?.on_camera && clip.avatar_path ? clip.avatar_path : '';
  const bgmFrames = bgm_volume_curve?.frames || [];
  const bgmVolumes = bgm_volume_curve?.volumes || [];

  return (
    <AbsoluteFill style={{
      backgroundColor: '#060912',
      color: palette?.ink || '#FFFFFF',
      fontFamily: fonts.notoSansSc,
    }}>
      {palette ? <StyledBackdrop palette={palette} index={clip ? clips.indexOf(clip) : 0} count={clips.length} /> :
        <PosterInspiredBackdrop width={width} height={height} frame={frame} fps={fps} />}
      {!palette && template?.background ? (
        <Img
          src={resolveMediaSrc(template.background)}
          style={{
            position: 'absolute',
            inset: 0,
            width: '100%',
            height: '100%',
            objectFit: 'cover',
            opacity: 0.24,
          }}
        />
      ) : null}
      <div style={{
        position: 'absolute',
        inset: 0,
        background: palette ? 'none' : 'linear-gradient(180deg, rgba(5, 8, 22, 0.04), rgba(5, 8, 22, 0.3) 70%, rgba(5, 8, 22, 0.48))',
      }} />

      <div style={{
        position: 'absolute',
        left: 48,
        right: safeRight,
        top: 54,
        display: 'flex',
        justifyContent: 'space-between',
        alignItems: 'center',
      }}>
        <div style={{display: 'flex', alignItems: 'center', gap: 14}}>
          <div style={{
            width: 18,
            height: 18,
            borderRadius: 5,
            background: 'linear-gradient(135deg, #73F7FF, #597BFF)',
            boxShadow: '0 0 20px rgba(73, 195, 255, 0.75)',
            ...(palette ? {background: palette.accent, boxShadow: 'none'} : {}),
          }} />
          <div style={{
            fontSize: 30,
            fontWeight: 800,
            letterSpacing: 1.2,
            textShadow: '0 0 18px rgba(85, 153, 255, 0.3)',
          }}>{series}</div>
        </div>
        <div style={{display: 'flex', alignItems: 'center', gap: 14}}>
          {aiDisclosure ? <div style={{maxWidth: width * 0.34, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', padding: '8px 14px', borderRadius: 999, border: '1px solid rgba(143, 178, 255, 0.3)', background: 'rgba(255,255,255,0.08)', fontSize: 19, color: palette?.ink || '#D7E3FF'}}>{aiDisclosure}</div> : null}
          <div style={{padding: '8px 18px', borderRadius: 999, border: '1px solid rgba(93, 204, 255, 0.45)', background: 'rgba(38, 93, 160, 0.24)', fontSize: 26, fontWeight: 700, color: '#91E7FF', ...captionPlate(palette)}}>{chapterLabel[clip?.chapter || ''] || '快讯'}</div>
        </div>
      </div>

      <div style={{
        position: 'absolute',
        left: 48,
        right: safeRight,
        top: 118,
        height: height * 0.178,
        overflow: 'hidden',
        padding: '14px 24px 14px 30px',
        boxSizing: 'border-box',
        borderRadius: 20,
        border: '1px solid rgba(126, 186, 255, 0.34)',
        background: 'linear-gradient(105deg, rgba(17, 37, 82, 0.9), rgba(8, 13, 31, 0.78) 72%, rgba(47, 28, 83, 0.55))',
        boxShadow: '0 16px 42px rgba(0, 0, 0, 0.26), inset 0 1px 0 rgba(255, 255, 255, 0.08)',
        opacity: 0.7 + titleProgress * 0.3,
        transform: `translateY(${(1 - titleProgress) * 18}px)`,
        textShadow: '0 4px 24px rgba(43, 91, 191, 0.38)',
        ...(palette ? {border: 'none', background: palette.surface, borderRadius: palette.radius, boxShadow: 'none'} : {}),
      }}>
        <div style={{position: 'absolute', left: 0, top: 0, bottom: 0, width: 8, background: palette?.accent || 'linear-gradient(180deg, #5CE1FF, #2E40FF 62%, #7C5CFF)', boxShadow: palette ? 'none' : '0 0 24px rgba(92, 225, 255, 0.62)'}} />
        <div style={{position: 'absolute', top: 0, bottom: 0, width: '32%', left: `${titleSweep}%`, transform: 'skewX(-22deg)', opacity: frame < 38 ? 1 : 0, background: 'linear-gradient(90deg, transparent, rgba(152,239,255,0.24), transparent)'}} />
        <div style={{
          position: 'relative',
          display: 'flex',
          flexDirection: 'column',
          justifyContent: 'center',
          height: '100%',
          gap: 4,
        }}>
          {visibleTitleLines.map((line, index) => {
            const lineProgress = interpolate(frame, [index * 5, 18 + index * 5], [0, 1], {
              extrapolateLeft: 'clamp',
              extrapolateRight: 'clamp',
              easing: Easing.out(Easing.cubic),
            });
            return <div key={`${index}-${line}`} data-digital-news-headline={index} style={{
              fontSize: titleSizes[index],
              lineHeight: 1.045,
              fontWeight: 850,
              color: index === 2 ? palette?.accent || '#FFE45C' : palette?.ink || '#FFFFFF',
              whiteSpace: 'nowrap',
              opacity: lineProgress,
              transform: `translateX(${(1 - lineProgress) * (index % 2 ? 22 : -22)}px)`,
              textShadow: palette ? 'none' : index === 2
                ? '0 0 26px rgba(255, 196, 48, 0.34)'
                : '0 4px 24px rgba(43, 91, 191, 0.38)',
            }}>{line}</div>;
          })}
        </div>
      </div>

      <div style={{
        position: 'absolute',
        left: 48,
        right: safeRight,
        top: height * 0.25,
        height: evidenceHeight,
        borderRadius: 30,
        overflow: 'hidden',
        border: '2px solid rgba(103, 199, 255, 0.68)',
        boxSizing: 'border-box',
        background: '#111936',
        boxShadow: '0 0 0 1px rgba(159, 94, 255, 0.25), 0 18px 58px rgba(1, 5, 20, 0.56), 0 0 34px rgba(32, 141, 255, 0.18)',
        ...(palette ? {borderColor: palette.accent, borderRadius: palette.radius, boxShadow: 'none'} : {}),
        ...entrance,
      }}>
        <CutawayLayer shot={shot} frame={frame}>
          {clip ? <ShotVisual clip={clip} frame={frame} fps={fps} width={width - 48 - safeRight} height={evidenceHeight} /> : null}
        </CutawayLayer>
        <div style={{position: 'absolute', inset: 0, pointerEvents: 'none', background: 'linear-gradient(180deg, rgba(4, 10, 28, 0.15), transparent 26%, transparent 72%, rgba(6, 10, 25, 0.28) 100%)'}} />
        {!palette ? <div style={{position: 'absolute', left: 20, right: 20, top: 0, height: 5, background: 'linear-gradient(90deg, #73F7FF, #6684FF 55%, #C064FF)', boxShadow: '0 0 22px rgba(91, 188, 255, 0.68)'}} /> : null}
        {sourceLabel && Array.from(sourceLabel).length <= 16 ? <div style={{position: 'absolute', left: 20, top: 20, padding: '9px 16px', borderRadius: 999, border: '1px solid rgba(210, 227, 255, 0.24)', background: 'rgba(5, 10, 24, 0.76)', fontSize: 24, fontWeight: 650, color: '#E7F4FF'}}>{sourceLabel}</div> : null}
      </div>

      {avatar_path ? (
        <PresenterWindow path={avatar_path} playbackRate={playbackRate} accent={palette?.accent}
          size={avatarSize} right={avatarRight} bottom={avatarBottom} />
      ) : clip && legacyAvatar ? (
        <Sequence from={Math.round(clip.start * fps)} durationInFrames={Math.max(1, Math.round(clip.duration * fps))}>
          <PresenterWindow path={legacyAvatar} accent={palette?.accent} startFrame={Math.round((clip.avatar_start ?? 0) * fps)}
            playbackRate={playbackRate} size={avatarSize} right={avatarRight} bottom={avatarBottom} />
        </Sequence>
      ) : null}
      {avatar_path || legacyAvatar ? (
        <div style={{
          position: 'absolute',
          right: avatarRight + avatarSize * 0.5,
          bottom: avatarBottom - 48,
          transform: 'translateX(50%)',
          maxWidth: avatarSize + 96,
          overflow: 'hidden',
          textOverflow: 'ellipsis',
          whiteSpace: 'nowrap',
          padding: '8px 18px',
          borderRadius: 999,
          border: '1px solid rgba(112, 214, 255, 0.46)',
          background: 'rgba(11, 18, 45, 0.94)',
          boxShadow: '0 0 20px rgba(51, 143, 255, 0.18)',
          fontSize: 22,
          fontWeight: 700,
          color: '#B7F4FF',
          ...captionPlate(palette),
        }}>{presenter}</div>
      ) : null}

      {shownCaption ? (
        <div data-video-caption="" style={{
          position: 'absolute',
          left: 56,
          right: safeRight,
          bottom: height * 0.27,
          maxHeight: height * 0.105,
          overflow: 'hidden',
          padding: videoStyle ? '16px 26px' : '20px 26px',
          boxSizing: 'border-box',
          borderRadius: 22,
          border: '1px solid rgba(127, 206, 255, 0.38)',
          background: 'linear-gradient(120deg, rgba(15, 31, 66, 0.94), rgba(17, 18, 48, 0.94))',
          boxShadow: '0 12px 34px rgba(0, 0, 0, 0.38), inset 0 1px 0 rgba(255, 255, 255, 0.08)',
          fontSize: videoStyle ? page.size : 52,
          fontWeight: 700,
          lineHeight: 1.24,
          textAlign: 'center',
          textShadow: '0 2px 12px rgba(0, 0, 0, 0.25)',
          ...(videoStyle ? {
            whiteSpace: 'pre', ...captionPlate(palette),
          } : {textWrap: 'balance', display: '-webkit-box', WebkitBoxOrient: 'vertical', WebkitLineClamp: 2}),
        }}>{videoStyle ? page.text : shownCaption}</div>
      ) : null}

      {narration_path ? (
        <Audio src={resolveMediaSrc(narration_path)} playbackRate={playbackRate} preservePitch />
      ) : clips.map((item, index) => item.audio_path ? (
        <Sequence
          key={item.id || String(index)}
          from={Math.round(item.start * fps)}
          durationInFrames={Math.max(1, Math.round(item.duration * fps))}
        >
          <Audio
            src={resolveMediaSrc(item.audio_path)}
            playbackRate={playbackRate}
            preservePitch
          />
        </Sequence>
      ) : null)}
      {bgm_path && bgmFrames.length > 1 && bgmFrames.length === bgmVolumes.length ? <Audio
        src={resolveMediaSrc(bgm_path)}
        loop
        loopVolumeCurveBehavior="extend"
        volume={(audioFrame) => interpolate(
          audioFrame,
          bgmFrames,
          bgmVolumes,
          {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'},
        )}
      /> : null}
    </AbsoluteFill>
  );
};

export const digitalHumanNewsMetadata = ({props}: {props: DigitalHumanNewsProps}) => {
  const fps = props.fps || 24;
  const duration = props.duration || (props.clips || []).reduce((sum, clip) => Math.max(sum, clip.start + clip.duration), 0);
  return {
    durationInFrames: Math.max(1, Math.round(duration * fps)),
    fps,
    width: props.width || 1080,
    height: props.height || 1920,
  };
};
