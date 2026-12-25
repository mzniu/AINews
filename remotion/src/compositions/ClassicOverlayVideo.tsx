import React from 'react';
import {
  AbsoluteFill,
  Audio,
  Img,
  Sequence,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import {BGM_VOLUME} from '../lib/bgmVolume';
import {ClassicOverlayProps} from '../lib/types';
import {hexToRgb} from '../lib/colors';
import {fontStyles} from '../lib/fonts';
import {fontStyleForId} from '../lib/mediaFonts';
import type {MediaFontFace} from '../lib/types';
import {useMediaFontFaces} from '../lib/useMediaFontFaces';
import {mergeHighlightKeywords, splitHighlightSegments} from '../lib/text';
import {
  ANIM_TYPES,
  computeImageMotion,
  computeTitleSlideOffset,
  pickAnimType,
  textFadeAlpha,
} from '../lib/classicMotion';
import {defaultChronicleTemplate} from '../lib/defaultChronicleTemplate';
import {CoverIntro} from './CoverIntro';
import {MediaLayer, resolveMediaSrc, isVideoPath} from './MediaLayer';

type ClipProps = {
  src: string;
  durationInFrames: number;
  anim: string;
  imageYPercent: number;
  titleSlideEntrance: boolean;
  showSummary: boolean;
  summary: string;
  summaryKeywords: string[];
  titleBlock: React.ReactNode;
  backgroundImagePath: string;
  summaryFontSize: number;
  summaryFontStyle: React.CSSProperties;
};

const ClassicClip: React.FC<ClipProps> = ({
  src,
  durationInFrames,
  anim,
  imageYPercent,
  titleSlideEntrance,
  showSummary,
  summary,
  summaryKeywords,
  titleBlock,
  backgroundImagePath,
  summaryFontSize,
  summaryFontStyle,
}) => {
  const frame = useCurrentFrame();
  const {fps, width, height} = useVideoConfig();
  const t = frame / fps;
  const titleBottom = height * 0.22;
  const summaryTop = height * 0.82;
  const slotTop = titleBottom + 20;
  const slotBottom = summaryTop - 20;
  const slotH = Math.max(120, slotBottom - slotTop);
  const slotW = Math.max(120, width - 40);
  const motion = computeImageMotion(t, durationInFrames / fps, anim as typeof ANIM_TYPES[number], slotW, slotH);
  const titleOffset = titleSlideEntrance ? computeTitleSlideOffset(t) : 0;
  const summaryAlpha = textFadeAlpha(t);
  const pip = isVideoPath(src);

  const mediaStyle: React.CSSProperties = {
    opacity: motion.opacity,
    transform: motion.transform,
    transformOrigin: 'center center',
    clipPath: motion.clipPath,
    margin: '0 auto',
    display: 'block',
  };

  const summaryLines = summary.split('\n').filter(Boolean);

  return (
    <AbsoluteFill>
      <Img src={resolveMediaSrc(backgroundImagePath)} style={{width: '100%', height: '100%', objectFit: 'cover'}} />
      <div style={{position: 'absolute', left: 0, right: 0, top: 0, transform: `translateY(${titleOffset}px)`}}>
        {titleBlock}
      </div>
      <div
        style={{
          position: 'absolute',
          left: (width - slotW) / 2,
          width: slotW,
          top: slotTop + imageYPercent * height * 0.01,
          height: slotH,
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          overflow: 'hidden',
        }}
      >
        <MediaLayer
          src={src}
          width={pip ? slotW : '100%'}
          height={pip ? slotH : 'auto'}
          objectFit="contain"
          style={{
            ...mediaStyle,
            maxWidth: slotW,
            maxHeight: slotH,
          }}
        />
      </div>
      {showSummary && summary ? (
        <div
          style={{
            position: 'absolute',
            left: '8%',
            right: '8%',
            bottom: height * 0.1,
            opacity: summaryAlpha,
            color: '#FFFFFF',
            fontSize: summaryFontSize,
            lineHeight: 1.35,
            textAlign: 'center',
            textShadow: '0 2px 8px rgba(0,0,0,0.5)',
            ...summaryFontStyle,
          }}
        >
          {summaryLines.map((line, i) => {
            const segments = splitHighlightSegments(line, summaryKeywords);
            return (
              <div key={i}>
                {segments.map((seg, j) => (
                  <span key={j} style={{color: seg.highlight ? '#FFEC30' : '#FFFFFF'}}>{seg.text}</span>
                ))}
              </div>
            );
          })}
        </div>
      ) : null}
    </AbsoluteFill>
  );
};

export const ClassicOverlayVideo: React.FC<ClassicOverlayProps> = ({
  summary,
  main_line1,
  main_line2,
  subtitle,
  subtitle2,
  images,
  audioPath,
  backgroundImagePath = 'static/imgs/bg.png',
  tags = '',
  summaryHighlightKeywords = [],
  showSummary = true,
  titleFontSize = 60,
  subtitleFontSize,
  summaryFontSize = 34,
  titleFontId,
  subtitleFontId,
  summaryFontId,
  titleYPercent = 12,
  mainLine1Color = '#FFFFFF',
  mainLine2Color = '#FFFFFF',
  subtitleBarColor = '#FFEB3B',
  subtitleTextColor = '#000000',
  coverImagePath,
  coverIntroDurationSec = 0,
  mediaFontFaces,
}) => {
  const {fps} = useVideoConfig();
  useMediaFontFaces(mediaFontFaces);
  const titleFont = fontStyleForId(titleFontId, 'title', mediaFontFaces);
  const subtitleFont = fontStyleForId(subtitleFontId, 'subtitle', mediaFontFaces);
  const summaryFont = fontStyleForId(summaryFontId, 'summary', mediaFontFaces);
  const subSize = subtitleFontSize ?? Math.round(titleFontSize * 0.7);
  const sumSize = summaryFontSize ?? 34;
  const keywords = mergeHighlightKeywords(summaryHighlightKeywords, tags);
  const introFrames =
    coverImagePath && coverIntroDurationSec > 0
      ? Math.max(1, Math.round(coverIntroDurationSec * fps))
      : 0;
  let cursor = introFrames;

  const titleBlock = (
    <div
      style={{
        position: 'absolute',
        left: '8%',
        right: '8%',
        top: `${titleYPercent}%`,
        ...titleFont,
        fontSize: titleFontSize,
        lineHeight: 1.2,
        textShadow: '0 2px 8px rgba(0,0,0,0.45)',
      }}
    >
      {main_line1 ? <div style={{color: hexToRgb(mainLine1Color, '#FFFFFF')}}>{main_line1}</div> : null}
      {main_line2 ? <div style={{color: hexToRgb(mainLine2Color, '#FFFFFF')}}>{main_line2}</div> : null}
      {subtitle ? (
        <div
          style={{
            marginTop: 12,
            fontSize: subSize,
            background: hexToRgb(subtitleBarColor, '#FFEB3B'),
            color: hexToRgb(subtitleTextColor, '#111111'),
            display: 'inline-block',
            padding: '4px 12px',
            borderRadius: 8,
            ...subtitleFont,
          }}
        >
          {subtitle}
        </div>
      ) : null}
      {subtitle2 ? (
        <div
          style={{
            marginTop: 8,
            fontSize: Math.round(subSize * 0.9),
            background: hexToRgb(subtitleBarColor, '#FFEB3B'),
            color: hexToRgb(subtitleTextColor, '#111111'),
            display: 'inline-block',
            padding: '4px 12px',
            borderRadius: 8,
            ...subtitleFont,
          }}
        >
          {subtitle2}
        </div>
      ) : null}
    </div>
  );

  return (
    <AbsoluteFill>
      {coverImagePath && introFrames > 0 && images.length > 0 ? (
        <Sequence from={0} durationInFrames={introFrames}>
          <CoverIntro
            draft={{
              main_line1,
              main_line2,
              sub_title: subtitle,
              sub_title2: subtitle2,
              summary,
              tags,
              highlight_keywords: summaryHighlightKeywords,
            }}
            template={defaultChronicleTemplate}
            heroSrc={images[0].path}
          />
        </Sequence>
      ) : null}

      {images.map((clip, index) => {
        const durationInFrames = Math.max(1, Math.round(clip.duration * fps));
        const from = cursor;
        cursor += durationInFrames;
        const anim =
          clip.animation && clip.animation !== 'auto'
            ? clip.animation
            : pickAnimType(index, images.length);
        return (
          <Sequence key={`${clip.path}-${index}`} from={from} durationInFrames={durationInFrames}>
            <ClassicClip
              src={clip.path}
              durationInFrames={durationInFrames}
              anim={anim}
              imageYPercent={clip.imageYPercent ?? 0}
              titleSlideEntrance={index === 0}
              showSummary={showSummary}
              summary={summary}
              summaryKeywords={keywords}
              titleBlock={titleBlock}
              backgroundImagePath={backgroundImagePath}
              summaryFontSize={sumSize}
              summaryFontStyle={summaryFont}
            />
          </Sequence>
        );
      })}
      {audioPath ? <Audio src={resolveMediaSrc(audioPath)} volume={BGM_VOLUME} /> : null}
    </AbsoluteFill>
  );
};
