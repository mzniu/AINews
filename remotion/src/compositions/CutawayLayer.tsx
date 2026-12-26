import React from 'react';
import {AbsoluteFill, Freeze, OffthreadVideo, Sequence} from 'remotion';
import {MediaLayer, resolveMediaSrc} from './MediaLayer';

export type Cutaway = {
  from_frame: number;
  frames: number;
  visual:
    | {type: 'base'}
    | {type: 'image'; path: string; source_label?: string}
    | {type: 'video'; path: string; source_frames: number; trim_frames: number};
};

// Hold the last shot through inter-sentence silence and outgoing transitions.
export const cutawayAt = (shots: Cutaway[] | undefined, frame: number) =>
  shots?.find((shot) => frame >= shot.from_frame && frame < shot.from_frame + shot.frames)
  ?? (shots?.length && frame >= shots[0].from_frame ? shots[shots.length - 1] : undefined);

export const CutawayLayer: React.FC<React.PropsWithChildren<{shot?: Cutaway; frame: number}>> = ({
  shot, frame, children,
}) => {
  if (!shot || shot.visual.type === 'base') return <>{children}</>;
  const visual = shot.visual;
  const last = visual.type === 'video'
    ? Math.min(shot.frames, visual.source_frames - visual.trim_frames) - 1
    : shot.frames - 1;
  return (
    <Sequence from={shot.from_frame} layout="none">
      <Freeze frame={last} active={frame - shot.from_frame >= last}>
        <AbsoluteFill style={{backgroundColor: '#0B1120', alignItems: 'center', justifyContent: 'center'}}>
          {visual.type === 'video' ? (
            <OffthreadVideo src={resolveMediaSrc(visual.path)} startFrom={visual.trim_frames} muted
              style={{width: '100%', height: '100%', objectFit: 'contain'}} />
          ) : <MediaLayer src={visual.path} width="100%" height="100%" objectFit="contain" />}
        </AbsoluteFill>
      </Freeze>
    </Sequence>
  );
};
