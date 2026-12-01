import React from 'react';
import {AbsoluteFill, Audio, Img, OffthreadVideo, useCurrentFrame, useVideoConfig} from 'remotion';
import {fonts} from '../lib/fonts';

type Visual = {
  type?: string;
  path?: string;
  text?: string;
  value?: string;
};

type Clip = {
  id?: string;
  start: number;
  duration: number;
  text?: string;
  visual?: Visual;
  audio_path?: string;
  avatar_path?: string;
};

export type NarratedCutProps = {
  clips?: Clip[];
  duck?: {db?: number; fade?: number};
  width?: number;
  height?: number;
  fps?: number;
  duration?: number;
  aiDisclosure?: string;
};

const captionPages = (text: string): string[] => {
  const chars = Array.from(text || '');
  const pages: string[] = [];
  for (let index = 0; index < chars.length; index += 8) {
    pages.push(chars.slice(index, index + 8).join(''));
  }
  return pages.length ? pages : [''];
};

const captionFor = (clip: Clip): string => {
  if (clip.visual?.type === 'card') {
    return [clip.visual.text, clip.visual.value].filter(Boolean).join(' ');
  }
  return clip.text || '';
};

export const NarratedCut: React.FC<NarratedCutProps> = ({clips = [], aiDisclosure = ''}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const time = frame / Math.max(fps, 1);
  const clip = clips.find((item, index) => {
    const end = item.start + item.duration;
    return time >= item.start && (time < end || index === clips.length - 1);
  });
  if (!clip) {
    return <AbsoluteFill style={{backgroundColor: '#111'}} />;
  }
  const pages = captionPages(captionFor(clip));
  const local = Math.max(0, time - clip.start);
  const pageIndex = Math.min(pages.length - 1, Math.floor((local / Math.max(clip.duration, 0.01)) * pages.length));
  const picture = clip.visual?.type === 'avatar' && clip.avatar_path
    ? <OffthreadVideo src={clip.avatar_path} />
    : clip.visual?.type === 'image' && clip.visual.path
      ? <Img src={clip.visual.path} style={{width: '100%', height: '100%', objectFit: 'cover'}} />
      : (
        <AbsoluteFill style={{backgroundColor: '#102033', color: '#fff', justifyContent: 'center', alignItems: 'center', padding: 80}}>
          <div style={{fontSize: 64, textAlign: 'center'}}>{clip.visual?.text}</div>
          <div style={{fontSize: 88, marginTop: 24}}>{clip.visual?.value}</div>
        </AbsoluteFill>
      );
  return (
    <AbsoluteFill style={{backgroundColor: '#000'}}>
      {picture}
      {clip.audio_path ? <Audio src={clip.audio_path} /> : null}
      {aiDisclosure ? (
        <div style={{
          position: 'absolute',
          left: 28,
          bottom: 28,
          color: 'rgba(255,255,255,0.85)',
          fontSize: 22,
          fontFamily: fonts.notoSansSc,
        }}
        >
          {aiDisclosure}
        </div>
      ) : null}
      <AbsoluteFill style={{justifyContent: 'flex-end', alignItems: 'center', paddingBottom: 180}}>
        <div style={{color: '#fff', fontSize: 56, background: 'rgba(0,0,0,0.5)', padding: '10px 18px'}}>
          {pages[pageIndex]}
        </div>
      </AbsoluteFill>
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
