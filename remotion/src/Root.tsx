import React from 'react';
import {VideoRemakeComposition} from './compositions/VideoRemake';
import {CalculateMetadataFunction, Composition} from 'remotion';
import {ChronicleVideo} from './compositions/ChronicleVideo';
import {ClassicOverlayVideo} from './compositions/ClassicOverlayVideo';
import {DigitalHumanNews, digitalHumanNewsMetadata, type DigitalHumanNewsProps} from './compositions/DigitalHumanNews';
import {MotionMicro, motionMicroMetadata, type MotionMicroProps} from './compositions/MotionMicro';
import {NarratedCut, narratedCutMetadata, type NarratedCutProps} from './compositions/NarratedCut';
import {PosterNewsVideo} from './compositions/PosterNewsVideo';
import {defaultChronicleTemplate} from './lib/defaultChronicleTemplate';
import {ChronicleVideoProps, ClassicOverlayProps, PosterNewsProps} from './lib/types';

const defaultChronicleProps: ChronicleVideoProps = {
  articleId: 'sample',
  draft: {
    main_line1: 'OpenAI 发布新模型',
    main_line2: '多模态能力再升级',
    sub_title: 'AI 快讯',
    summary: '小牛说：新模型在推理与视觉理解上均有提升，开发者 API 同步开放。',
    tags: '#OpenAI #多模态',
    highlight_keywords: ['OpenAI', '多模态'],
  },
  images: [
    {path: 'static/imgs/bg.png', duration: 3.5},
    {path: 'static/imgs/bg.png', duration: 3.5},
  ],
  audioPath: '',
  template: defaultChronicleTemplate,
};

const defaultClassicProps: ClassicOverlayProps = {
  summary: '这是一条用于 Remotion 预览的示例摘要。',
  main_line1: '突发！AI 行业',
  main_line2: '又有大动作',
  subtitle: '快讯',
  images: [{path: 'static/imgs/bg.png', duration: 3.5}],
  backgroundImagePath: 'static/imgs/bg.png',
  showSummary: true,
};

const clipDurationSec = (images: {duration: number}[]): number =>
  Math.max(0.1, images.reduce((sum, img) => sum + img.duration, 0));

const chronicleMetadata: CalculateMetadataFunction<ChronicleVideoProps> = ({props}) => {
  const fps = props.template?.canvas?.fps || 24;
  const intro = props.coverImagePath ? props.coverIntroDurationSec || 1 : 0;
  return {
    durationInFrames: Math.max(1, Math.round((intro + clipDurationSec(props.images)) * fps)),
    fps,
    width: props.template?.canvas?.width || 1080,
    height: props.template?.canvas?.height || 1920,
  };
};

const classicMetadata: CalculateMetadataFunction<ClassicOverlayProps> = ({props}) => {
  const intro = props.coverImagePath ? props.coverIntroDurationSec || 1 : 0;
  return {
    durationInFrames: Math.max(1, Math.round((intro + clipDurationSec(props.images)) * 24)),
    fps: 24,
    width: 1080,
    height: 1920,
  };
};

const defaultPosterProps: PosterNewsProps = {
  articleId: 'sample',
  titleLines: [
    {text: 'LG 给游戏画面加侧栏', fontSize: 76, top: 116, height: 94},
    {text: '遇到陌生敌人直接问 AI', fontSize: 76, top: 210, height: 94},
    {text: '看攻略不用切换窗口', fontSize: 76, top: 304, height: 94, bar: 'blue'},
  ],
  bodyLines: [],
  images: [{
    path: 'static/imgs/bg.png', duration: 3, aspect: 0,
    caption: {
      lines: [
        [{text: '游戏在主屏运行，助手留在侧栏。', tone: 'plain'}],
        [{text: '玩家可以直接问下一步该往哪走。', tone: 'plain'}],
        [{text: '助手能结合角色血量和场景给建议。', tone: 'plain'}],
        [{text: '使用前需在电脑上安装配套软件。', tone: 'plain'}],
      ],
      fontSize: 43, lineHeight: 58,
      panel: {left: 18, top: 1229, width: 1043, height: 461, inset: 33},
    },
  }],
  template: {
    copy_strategy: 'editorial-v3',
    canvas: {width: 1080, height: 1920, fps: 30},
    layout: {card_top_percent: 21.5, card_bottom_percent: 61.5, card_left_percent: 1.7, card_right_percent: 98.3},
    palette: {ink: '#0C1047', blue_a: '#4955EF', blue_b: '#5755DF', violet: '#7F8BFF', text: '#FFFFFF', body_text: '#F3F6FF'},
  },
};

const posterMetadata: CalculateMetadataFunction<PosterNewsProps> = ({props}) => {
  const fps = props.template?.canvas?.fps || 30;
  return {
    durationInFrames: Math.max(1, Math.round(clipDurationSec(props.images) * fps)),
    fps,
    width: props.template?.canvas?.width || 1080,
    height: props.template?.canvas?.height || 1920,
  };
};

const defaultMotionMicroProps: MotionMicroProps = {
  template: 'quote',
  durationSec: 5,
  quote: {text: '示例金句', source: '来源稿'},
};

const defaultNarratedProps: NarratedCutProps = {
  width: 1080,
  height: 1920,
  fps: 24,
  duration: 30,
  duck: {db: -20, fade: 0.2},
  clips: [
    {
      id: 'l1',
      start: 0,
      duration: 30,
      text: '示例口播',
      visual: {type: 'card', text: '示例口播', value: ''},
    },
  ],
};

const defaultDigitalHumanProps: DigitalHumanNewsProps = {
  width: 1080,
  height: 1920,
  fps: 24,
  duration: 8,
  title: 'AI 快讯示例',
  series: 'AINews',
  presenter: 'AINews 主播',
  clips: [{
    id: 'digital-demo',
    start: 0,
    duration: 8,
    chapter: 'opening',
    text: '这是数字人口播快讯的版式预览。',
    caption: '这是数字人口播快讯的版式预览。',
    visual: {type: 'card', text: '数字人', value: 'NEWS'},
  }],
};

export const RemotionRoot: React.FC = () => {
  return (
    <>
      <VideoRemakeComposition />
      <Composition
        id="ChronicleVideo"
        component={ChronicleVideo}
        durationInFrames={Math.round(clipDurationSec(defaultChronicleProps.images) * 24)}
        fps={24}
        width={1080}
        height={1920}
        defaultProps={defaultChronicleProps}
        calculateMetadata={chronicleMetadata}
      />
      <Composition
        id="ClassicOverlayVideo"
        component={ClassicOverlayVideo}
        durationInFrames={Math.round(clipDurationSec(defaultClassicProps.images) * 24)}
        fps={24}
        width={1080}
        height={1920}
        defaultProps={defaultClassicProps}
        calculateMetadata={classicMetadata}
      />
      <Composition
        id="NarratedCut"
        component={NarratedCut}
        durationInFrames={30 * 24}
        fps={24}
        width={1080}
        height={1920}
        defaultProps={defaultNarratedProps}
        calculateMetadata={narratedCutMetadata}
      />
      <Composition
        id="DigitalHumanNews"
        component={DigitalHumanNews}
        durationInFrames={8 * 24}
        fps={24}
        width={1080}
        height={1920}
        defaultProps={defaultDigitalHumanProps}
        calculateMetadata={digitalHumanNewsMetadata}
      />
      <Composition
        id="MotionMicro"
        component={MotionMicro}
        durationInFrames={5 * 30}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={defaultMotionMicroProps}
        calculateMetadata={motionMicroMetadata}
      />
      <Composition
        id="PosterNewsVideo"
        component={PosterNewsVideo}
        durationInFrames={90}
        fps={30}
        width={1080}
        height={1920}
        defaultProps={defaultPosterProps}
        calculateMetadata={posterMetadata}
      />
    </>
  );
};
