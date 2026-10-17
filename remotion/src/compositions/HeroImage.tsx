import React from 'react';
import {heroMotionAt} from '../lib/motion';
import {MediaLayer} from './MediaLayer';

type Props = {
  src: string;
  width: number;
  height: number;
  frame: number;
  fps: number;
  durationInFrames: number;
  effect: string;
  endScale: number;
  pan: number;
};

export const HeroImage: React.FC<Props> = ({
  src,
  width,
  height,
  frame,
  fps,
  durationInFrames,
  effect,
  endScale,
  pan,
}) => {
  const t = frame / fps;
  const durationSec = durationInFrames / fps;
  const {scale} = heroMotionAt(t, durationSec, effect, endScale, pan);

  const zoom = Math.min(1, Math.max(0.05, scale));
  const transform = `scale(${zoom})`;

  return (
    <div
      style={{
        width,
        height,
        overflow: 'hidden',
        borderRadius: 0,
        backgroundColor: '#111',
      }}
    >
      <MediaLayer
        src={src}
        width="100%"
        height="100%"
        objectFit="contain"
        playbackRate={1}
        style={{
          transform,
          transformOrigin: 'center center',
        }}
      />
    </div>
  );
};
