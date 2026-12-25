import React from 'react';
import {
  AbsoluteFill,
  Easing,
  interpolate,
  spring,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import {fonts} from '../lib/fonts';

export type MotionMicroProps = {
  template: 'quote' | 'compare' | 'kinetic_counter' | 'timeline' | 'list';
  durationSec: number;
  quote?: {text?: string; source?: string};
  compare?: {
    title?: string;
    left?: {label?: string; value?: number};
    right?: {label?: string; value?: number};
    unit?: string;
    highlight?: 'left' | 'right';
  };
  kinetic_counter?: {
    label?: string;
    value?: number;
    suffix?: string;
    decimals?: number;
  };
  timeline?: {
    title?: string;
    events?: Array<{when?: string; text?: string}>;
  };
  list?: {title?: string; items?: string[]};
};

const BG = '#070B10';
const ACCENT = '#FFE14A';
const MUTED = 'rgba(255,255,255,0.72)';

const fadeIn = (frame: number, start: number, span = 14) =>
  interpolate(frame, [start, start + span], [0, 1], {
    extrapolateLeft: 'clamp',
    extrapolateRight: 'clamp',
    easing: Easing.out(Easing.cubic),
  });

export const MotionMicro: React.FC<MotionMicroProps> = (props) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const template = props.template || 'quote';

  if (template === 'kinetic_counter') {
    const block = props.kinetic_counter || {};
    const label = String(block.label || '');
    const suffix = String(block.suffix || '');
    const decimals = Math.max(0, Math.min(2, Number(block.decimals ?? 0)));
    const target = Number(block.value ?? 0);
    const progress = spring({frame, fps, config: {damping: 18, stiffness: 90}});
    const shown = target * progress;
    const text =
      decimals > 0 ? shown.toFixed(decimals) : String(Math.round(shown));
    return (
      <AbsoluteFill style={{backgroundColor: BG, justifyContent: 'center', alignItems: 'center', padding: 72}}>
        <p style={{color: MUTED, fontFamily: fonts.notoSansSc, fontSize: 40, margin: 0}}>{label}</p>
        <p
          style={{
            color: '#FFFFFF',
            fontFamily: fonts.notoSansSc,
            fontWeight: 700,
            fontSize: 120,
            margin: '16px 0 0',
            opacity: fadeIn(frame, 6),
            transform: `scale(${interpolate(progress, [0, 1], [0.92, 1])})`,
          }}
        >
          {text}
          {suffix ? <span style={{fontSize: 48, color: ACCENT}}>{suffix}</span> : null}
        </p>
      </AbsoluteFill>
    );
  }

  if (template === 'compare') {
    const block = props.compare || {};
    const left = block.left || {};
    const right = block.right || {};
    const unit = String(block.unit || '');
    const title = String(block.title || '对照');
    const hi = block.highlight === 'right' ? 1 : 0;
    const max = Math.max(Number(left.value ?? 0), Number(right.value ?? 0), 1);
    const bars = [
      {label: String(left.label || 'A'), value: Number(left.value ?? 0), side: 'left'},
      {label: String(right.label || 'B'), value: Number(right.value ?? 0), side: 'right'},
    ];
    return (
      <AbsoluteFill style={{backgroundColor: BG, padding: '120px 64px'}}>
        <h2 style={{color: '#FFF', fontFamily: fonts.notoSansSc, fontSize: 48, margin: 0}}>{title}</h2>
        <p style={{color: MUTED, fontFamily: fonts.notoSansSc, fontSize: 28, margin: '8px 0 40px'}}>{unit}</p>
        <div style={{display: 'flex', gap: 32, flex: 1, alignItems: 'flex-end'}}>
          {bars.map((bar, index) => {
            const grow = spring({frame: frame - index * 8, fps, config: {damping: 16}});
            const height = interpolate(bar.value / max, [0, 1], [0.12, 0.88]) * grow;
            const active = index === hi;
            return (
              <div key={bar.side} style={{flex: 1, display: 'flex', flexDirection: 'column', alignItems: 'center'}}>
                <div
                  style={{
                    width: '100%',
                    height: `${height * 420}px`,
                    borderRadius: 16,
                    background: active
                      ? 'linear-gradient(180deg, #5B8CFF 0%, #2E4AFF 100%)'
                      : 'linear-gradient(180deg, #3A4555 0%, #1E2630 100%)',
                    boxShadow: active ? '0 0 40px rgba(91,140,255,0.45)' : 'none',
                    opacity: fadeIn(frame, 10 + index * 6),
                  }}
                />
                <p style={{color: '#FFF', fontFamily: fonts.notoSansSc, fontSize: 34, margin: '18px 0 4px'}}>
                  {bar.label}
                </p>
                <p style={{color: ACCENT, fontFamily: fonts.notoSansSc, fontSize: 44, fontWeight: 700, margin: 0}}>
                  {bar.value}
                  {unit}
                </p>
              </div>
            );
          })}
        </div>
      </AbsoluteFill>
    );
  }

  if (template === 'quote') {
    const text = String(props.quote?.text || '');
    const source = String(props.quote?.source || '');
    return (
      <AbsoluteFill
        style={{
          backgroundColor: BG,
          justifyContent: 'center',
          padding: '80px 64px',
        }}
      >
        <div style={{borderLeft: `6px solid ${ACCENT}`, paddingLeft: 28, opacity: fadeIn(frame, 4)}}>
          <p
            style={{
              color: '#FFFFFF',
              fontFamily: fonts.notoSansSc,
              fontWeight: 700,
              fontSize: 52,
              lineHeight: 1.45,
              margin: 0,
            }}
          >
            {text}
          </p>
          {source ? (
            <p
              style={{
                color: MUTED,
                fontFamily: fonts.notoSansSc,
                fontSize: 30,
                margin: '24px 0 0',
                opacity: fadeIn(frame, 20),
              }}
            >
              — {source}
            </p>
          ) : null}
        </div>
      </AbsoluteFill>
    );
  }

  if (template === 'timeline') {
    const block = props.timeline || {};
    const title = String(block.title || '');
    const events = (block.events || []).slice(0, 4);
    return (
      <AbsoluteFill style={{backgroundColor: BG, padding: '100px 56px'}}>
        {title ? (
          <h2 style={{color: '#FFF', fontFamily: fonts.notoSansSc, fontSize: 44, margin: '0 0 36px'}}>{title}</h2>
        ) : null}
        <div style={{position: 'relative', flex: 1}}>
          <div
            style={{
              position: 'absolute',
              left: 18,
              top: 8,
              bottom: 8,
              width: 4,
              background: 'rgba(255,255,255,0.2)',
              borderRadius: 4,
            }}
          />
          {events.map((ev, index) => {
            const when = String(ev.when || '');
            const text = String(ev.text || '');
            const start = 8 + index * 18;
            return (
              <div
                key={`${index}-${text}`}
                style={{
                  display: 'flex',
                  gap: 20,
                  marginBottom: 28,
                  opacity: fadeIn(frame, start),
                  transform: `translateX(${interpolate(fadeIn(frame, start), [0, 1], [24, 0])}px)`,
                }}
              >
                <div
                  style={{
                    width: 20,
                    height: 20,
                    borderRadius: 999,
                    background: ACCENT,
                    marginTop: 8,
                    flexShrink: 0,
                  }}
                />
                <div>
                  {when ? (
                    <p style={{color: ACCENT, fontFamily: fonts.notoSansSc, fontSize: 28, margin: 0}}>{when}</p>
                  ) : null}
                  <p style={{color: '#FFF', fontFamily: fonts.notoSansSc, fontSize: 36, margin: when ? '6px 0 0' : 0}}>
                    {text}
                  </p>
                </div>
              </div>
            );
          })}
        </div>
      </AbsoluteFill>
    );
  }

  const block = props.list || {};
  const title = String(block.title || '');
  const items = (block.items || []).slice(0, 4);
  return (
    <AbsoluteFill style={{backgroundColor: BG, padding: '100px 64px'}}>
      {title ? (
        <h2 style={{color: '#FFF', fontFamily: fonts.notoSansSc, fontSize: 44, margin: '0 0 32px'}}>{title}</h2>
      ) : null}
      {items.map((item, index) => (
        <div
          key={`${index}-${item}`}
          style={{
            display: 'flex',
            gap: 16,
            alignItems: 'flex-start',
            marginBottom: 22,
            opacity: fadeIn(frame, 6 + index * 14),
          }}
        >
          <span
            style={{
              color: BG,
              background: ACCENT,
              fontFamily: fonts.notoSansSc,
              fontWeight: 700,
              fontSize: 28,
              width: 40,
              height: 40,
              borderRadius: 8,
              display: 'inline-flex',
              alignItems: 'center',
              justifyContent: 'center',
              flexShrink: 0,
            }}
          >
            {index + 1}
          </span>
          <p style={{color: '#FFF', fontFamily: fonts.notoSansSc, fontSize: 38, lineHeight: 1.35, margin: 0}}>
            {item}
          </p>
        </div>
      ))}
    </AbsoluteFill>
  );
};

export const motionMicroMetadata = ({props}: {props: MotionMicroProps}) => {
  const fps = 30;
  const sec = Math.min(8, Math.max(3, Number(props.durationSec) || 5));
  return {
    durationInFrames: Math.max(1, Math.round(sec * fps)),
    fps,
    width: 1080,
    height: 1920,
  };
};