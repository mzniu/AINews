import React from 'react';
import {AbsoluteFill, Audio, Composition, useCurrentFrame, useVideoConfig} from 'remotion';
import {fonts} from '../lib/fonts';
import {CutawayLayer, cutawayAt, type Cutaway} from './CutawayLayer';
import {MediaLayer, resolveMediaSrc} from './MediaLayer';
import {paletteFor, type VideoStyle} from './VideoStyle';

type Shot = Cutaway & {presenter: 'full' | 'pip' | 'hidden'; position: 'left' | 'right'};
type Clip = {
  start: number;
  duration: number;
  text: string;
  words?: {text: string; start: number; end: number}[];
  cutaways?: Shot[];
};
type Props = {
  title: string;
  duration: number;
  clips: Clip[];
  narration_path: string;
  avatar_path: string;
  preview?: boolean;
  videoStyle?: VideoStyle;
};

// Use spoken word boundaries when available. Keep punctuation from the edited script.
const caption = (clip: Clip, seconds: number) => {
  const text = clip.text;
  const words = clip.words ?? [];
  let offset = Math.floor(text.length * Math.min(1, Math.max(0, seconds / clip.duration)));
  if (words.length > 1) {
    let cursor = 0;
    for (const word of words) {
      const at = text.indexOf(word.text, cursor);
      if (at === -1) break;
      if (word.start <= seconds) offset = at;
      cursor = at + word.text.length;
    }
  }
  const phrases = text.match(/.{1,22}(?:[，。！？；、,.!?]|$)|.{1,22}/gu) ?? [text];
  for (const phrase of phrases) {
    if (offset < phrase.length) return phrase;
    offset -= phrase.length;
  }
  return phrases[phrases.length - 1];
};

export const VideoRemake: React.FC<Props> = (props) => {
  const frame = useCurrentFrame();
  const {fps, durationInFrames} = useVideoConfig();
  const clip = [...props.clips].reverse().find(c => Math.round(c.start * fps) <= frame) ?? props.clips[0];
  const shot = cutawayAt(clip.cutaways, frame) as Shot | undefined;
  const media = shot?.visual;
  // A short screen recording returns to the presenter instead of freezing an operation.
  const exhausted = shot && media?.type === 'video'
    && frame - shot.from_frame >= media.source_frames - media.trim_frames;
  const layout = exhausted ? 'full' : shot?.presenter ?? 'full';
  const pip = layout === 'pip';
  const palette = paletteFor(props.videoStyle);
  const accent = palette?.accent ?? '#73EDCD';
  const text = caption(clip, frame / fps - clip.start);
  const large = props.videoStyle?.caption === 'large';
  const progress = (frame + 1) / durationInFrames;
  const background = palette?.background ?? '#0B1729';
  const ink = palette?.ink ?? '#F6F8FD';
  const elapsed = frame - (shot?.from_frame ?? 0);
  const soft = props.videoStyle?.transition === 'soft' ? Math.min(1, (elapsed + 1) / 5) : 1;
  return (
    <AbsoluteFill style={{background, color: ink, fontFamily: fonts.notoSansSc}}>
      {props.narration_path && <Audio src={resolveMediaSrc(props.narration_path)} />}
      {layout !== 'full' && (
        <AbsoluteFill style={{opacity: soft}}>
          <CutawayLayer shot={shot} frame={frame}>
            <AbsoluteFill style={{justifyContent: 'center', padding: '0 96px'}}>
              <div style={{height: 12, width: 120, background: accent, marginBottom: 60}}/>
              <div style={{fontSize: 78, fontWeight: 800, lineHeight: 1.4, overflowWrap: 'anywhere'}}>
                {text}
              </div>
            </AbsoluteFill>
          </CutawayLayer>
        </AbsoluteFill>
      )}
      {/* Never wrap this layer in a per-shot Sequence. Re-entry samples the global frame. */}
      {layout !== 'hidden' && props.avatar_path && (
        <div style={pip ? {
          position: 'absolute', top: 140, [shot?.position ?? 'right']: 56, width: 272, height: 330,
          borderRadius: 42, overflow: 'hidden', border: '5px solid ' + accent,
          boxShadow: '0 12px 42px #0005', background,
        } : {position: 'absolute', inset: 0}}>
          <MediaLayer src={props.avatar_path} width="100%" height="100%" objectFit="cover" playbackRate={1}/>
        </div>
      )}
      {media?.type !== 'base' && layout !== 'full' && (
        <div style={{position: 'absolute', top: 154, left: pip && shot?.position === 'left' ? 380 : 68,
          width: pip ? 630 : 940, color: '#fff', fontSize: 50, fontWeight: 800, textShadow: '0 2px 12px #000',
          overflow: 'hidden', display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical'}}>
          {props.title}
        </div>
      )}
      {props.preview && <div style={{position: 'absolute', top: 42, left: 52, color: '#fff',
        background: '#101827DA', fontSize: 32, padding: '8px 24px', borderRadius: 22}}>样片 · 形象定帧</div>}
      {!(layout !== 'full' && media?.type === 'base') &&
        <div style={{position: 'absolute', left: 70, right: 70, bottom: 228, textAlign: 'center'}}>
          <div style={{display: 'inline-block', background: '#071121DE', borderRadius: 24, padding: '18px 34px',
            color: 'white', fontWeight: 800, fontSize: large ? 65 : 56, lineHeight: 1.42, overflowWrap: 'anywhere'}}>
            {text}
          </div>
        </div>}
      <div style={{position: 'absolute', bottom: 0, height: 9, width: String(progress * 100) + '%', background: accent}} />
    </AbsoluteFill>
  );
};

export const VideoRemakeComposition = () => (
  <Composition id="VideoRemake" component={VideoRemake} durationInFrames={120} width={1080} height={1920} fps={24}
    defaultProps={{title: '', duration: 5, narration_path: '', avatar_path: '',
      clips: [{start: 0, duration: 5, text: '复刻原片'}]}}
    calculateMetadata={({props}) => ({durationInFrames: Math.max(1, Math.round(props.duration * 24))})}/>
);
