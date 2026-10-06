import React from 'react';
import {useCurrentFrame, useVideoConfig} from 'remotion';
import {SummaryAnimationConfig} from '../lib/summaryTypewriter';
import {ChronicleTemplate, Draft, MediaFontFace} from '../lib/types';
import {ChronicleFrame} from './ChronicleFrame';

type Props = {
  draft: Draft;
  template: ChronicleTemplate;
  heroSrc: string;
  motionEffect: string;
  endScale: number;
  pan: number;
  includeSummary?: boolean;
  clipGlobalStartSec?: number;
  summaryAnimCfg?: SummaryAnimationConfig;
  videoDurationSec?: number;
  mediaFontFaces?: MediaFontFace[];
};

export const ChronicleClip: React.FC<Props> = ({
  draft,
  template,
  heroSrc,
  motionEffect,
  endScale,
  pan,
  includeSummary = false,
  clipGlobalStartSec = 0,
  summaryAnimCfg,
  videoDurationSec,
  mediaFontFaces,
}) => {
  const frame = useCurrentFrame();
  const {fps, durationInFrames} = useVideoConfig();
  const globalTSec = clipGlobalStartSec + frame / fps;

  return (
    <ChronicleFrame
      draft={draft}
      template={template}
      heroSrc={heroSrc}
      frame={frame}
      fps={fps}
      durationInFrames={durationInFrames}
      motionEffect={motionEffect}
      endScale={endScale}
      pan={pan}
      includeHero={true}
      includeSummary={includeSummary}
      globalTSec={globalTSec}
      summaryAnimCfg={summaryAnimCfg}
      videoDurationSec={videoDurationSec}
      mediaFontFaces={mediaFontFaces}
    />
  );
};
