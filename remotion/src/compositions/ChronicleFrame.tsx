import React from 'react';
import {AbsoluteFill} from 'remotion';
import {ChronicleTemplate, Draft} from '../lib/types';
import {hexToRgb} from '../lib/colors';
import {mergeHighlightKeywords, splitHighlightSegments, wrapLine} from '../lib/text';
import {fontStyles} from '../lib/fonts';
import {MediaFontFace, typographyFontStyles} from '../lib/mediaFonts';
import {
  partialSummaryLines,
  shouldDrawSummaryCursor,
  SummaryAnimationConfig,
  summaryVisibleChars,
} from '../lib/summaryTypewriter';
import {HeroImage} from './HeroImage';
import {TechBackdrop} from './TechBackdrop';

type Props = {
  draft: Draft;
  template: ChronicleTemplate;
  heroSrc?: string;
  heroWidth?: number;
  heroHeight?: number;
  frame?: number;
  fps?: number;
  durationInFrames?: number;
  motionEffect?: string;
  endScale?: number;
  pan?: number;
  includeHero?: boolean;
  includeSummary?: boolean;
  globalTSec?: number;
  summaryAnimCfg?: SummaryAnimationConfig;
  videoDurationSec?: number;
  mediaFontFaces?: MediaFontFace[];
};

const pct = (value: number, total: number): number => Math.round(total * value);

export const ChronicleFrame: React.FC<Props> = ({
  draft,
  template,
  heroSrc,
  heroWidth = 0,
  heroHeight = 0,
  frame = 0,
  fps = 24,
  durationInFrames = 60,
  motionEffect = 'zoom_in',
  endScale = 1.22,
  pan = 0.7,
  includeHero = true,
  includeSummary = true,
  globalTSec = 0,
  summaryAnimCfg,
  videoDurationSec,
  mediaFontFaces,
}) => {
  const canvas = template.canvas || {};
  const width = canvas.width || 1080;
  const height = canvas.height || 1920;
  const palette = template.palette || {};
  const chrome = template.chrome || {};
  const typo = template.typography || {};
  const layout = template.layout || {};
  const roleFonts = typographyFontStyles(typo, mediaFontFaces);

  const textColor = hexToRgb(String(typo.main_line1_color || palette.text), 'rgb(244, 247, 250)');
  const muted = hexToRgb(String(palette.text_muted), 'rgb(139, 150, 168)');
  const accent = hexToRgb(String(palette.accent), 'rgb(61, 220, 255)');
  const accentDim = hexToRgb(String(palette.accent_dim), 'rgb(26, 106, 138)');
  const titleHi = hexToRgb(String(typo.title_highlight_color), 'rgb(255, 236, 48)');
  const hookColor = hexToRgb(String(typo.subtitle2_color), accent);
  const cardColor = hexToRgb(String(palette.card), 'rgb(255, 255, 255)');
  const summaryColor = hexToRgb(String(typo.summary_color || palette.text), textColor);

  const inset = pct(0.024, width);
  const titleSize = Number(typo.title_font_size || 64);
  const subSize = Number(typo.subtitle_font_size || 47);
  const brandSize = Number(typo.brand_font_size || 43);
  const brandSubSize = Number(typo.brand_sub_font_size || 28);
  const footerSize = Number(typo.footer_font_size || 40);

  const cardTop = pct(Number(layout.card_top_percent || 32) / 100, height);
  const cardBottom = pct(Number(layout.card_bottom_percent || 68) / 100, height);
  const cardLeft = pct(Number(layout.card_left_percent || 8) / 100, width);
  const cardRight = pct(Number(layout.card_right_percent || 92) / 100, width);
  const cardInset = layout.card_inset_px == null ? 16 : Number(layout.card_inset_px);

  const innerLeft = cardLeft + cardInset;
  const innerTop = cardTop + cardInset;
  const innerWidth = cardRight - cardLeft - cardInset * 2;
  const innerHeight = cardBottom - cardTop - cardInset * 2;

  const titleTop = layout.title_top_percent
    ? pct(Number(layout.title_top_percent) / 100, height)
    : pct(0.11 + Number(typo.top_pad_percent || 5) / 100, height);

  const titleKeywords = mergeHighlightKeywords(
    draft.highlight_keywords || [],
    draft.tags || '',
  );

  const renderHighlighted = (line: string, size: number, base: string, hi: string) => {
    const segments = splitHighlightSegments(line, titleKeywords);
    return (
      <span style={{fontSize: size, lineHeight: 1.15}}>
        {segments.map((seg, i) => (
          <span key={i} style={{color: seg.highlight ? hi : base}}>{seg.text}</span>
        ))}
      </span>
    );
  };

  const titleLines = [
    ...wrapLine(draft.main_line1 || '', 16).slice(0, 2),
    ...(draft.main_line2 ? wrapLine(draft.main_line2, 16).slice(0, 1) : []),
  ];

  const footerText = (draft.summary || '').replace(/^小牛说：/, '').trim();
  const summaryFontSize = Number(typo.summary_font_size || footerSize);
  const summaryWidthPct = Number(typo.summary_width_percent || 84) / 100;
  const summaryMaxChars = Math.max(8, Math.floor((width * summaryWidthPct) / (summaryFontSize * 0.55)));
  const footerLines = wrapLine(footerText, summaryMaxChars).slice(0, 3);
  const totalSummaryChars = footerLines.reduce((sum, line) => sum + line.length, 0);
  const summaryY = pct(Number(typo.summary_y_percent || 75.2) / 100, height);
  const footerY = pct(Number(typo.footer_y_percent || 85.2) / 100, height);
  const summaryAlign = String(typo.summary_align || 'left').trim().toLowerCase() === 'center'
    ? 'center'
    : 'left';
  const summaryX = typo.summary_x_px !== undefined
    ? Number(typo.summary_x_px)
    : pct(0.045, width) + 18;
  const summaryLineGap = Math.max(6, Math.round(summaryFontSize * 0.28));
  const summaryPadBottom = typo.summary_pad_bottom_px == null
    ? 12 + Math.round(summaryFontSize / 2)
    : Math.max(0, Number(typo.summary_pad_bottom_px));
  const titleLineGap = typo.title_line_gap_px == null
    ? 14
    : Math.max(0, Number(typo.title_line_gap_px));
  const placement = String(layout.title_placement || 'above_card');

  const useTypewriter = summaryAnimCfg?.mode === 'typewriter';
  const visibleCharCount = useTypewriter
    ? summaryVisibleChars(globalTSec, {
        totalChars: totalSummaryChars,
        animCfg: summaryAnimCfg!,
        contentStartT: 0,
        videoDuration: videoDurationSec,
      })
    : totalSummaryChars;
  const displayLines = useTypewriter
    ? partialSummaryLines(footerLines, visibleCharCount)
    : footerLines;
  const hasSummary = (includeSummary || useTypewriter) && footerLines.length > 0;
  const summaryPanelLeft = summaryAlign === 'center' ? undefined : summaryX - 16;
  const summaryPanelWidth = summaryAlign === 'center' ? undefined : width * summaryWidthPct + 32;
  const summaryHalos = [
    {x: 0.24, y: 0.40, size: 0.72, speed: 0.85, phase: 0},
    {x: 0.76, y: 0.34, size: 0.54, speed: 1.15, phase: 1.7},
    {x: 0.50, y: 0.68, size: 0.46, speed: 0.62, phase: 3.4},
  ].map((blob) => {
    const wave = globalTSec * blob.speed + blob.phase;
    return {
      left: `${(blob.x + 0.16 * Math.sin(wave)) * 100}%`,
      top: `${(blob.y + 0.18 * Math.cos(wave * 0.85)) * 100}%`,
      width: `${(blob.size + 0.12 * Math.sin(wave * 1.25)) * 100}%`,
      opacity: 0.1 + 0.06 * (0.5 + 0.5 * Math.sin(wave * 1.1)),
    };
  });
  const showCursor =
    useTypewriter &&
    summaryAnimCfg &&
    shouldDrawSummaryCursor(globalTSec, visibleCharCount, totalSummaryChars, summaryAnimCfg, 0);

  return (
    <AbsoluteFill>
      <TechBackdrop width={width} height={height} palette={palette} />
      <div style={{position: 'absolute', left: inset + 16, top: pct(0.038, height) + pct(Number(typo.top_pad_percent || 5) / 100, height), display: 'flex', alignItems: 'center', gap: 16}}>
        <div style={{width: 64, height: 64, border: `2px solid ${accent}`, display: 'flex', alignItems: 'center', justifyContent: 'center', color: textColor, fontSize: brandSize, ...roleFonts.title}}>
          {String(chrome.mark_glyph || '牛')}
        </div>
        <div>
          <div style={{color: textColor, fontSize: brandSize, ...roleFonts.title}}>{String(chrome.brand || 'AI 资讯')}</div>
          {chrome.brand_sub ? (
            <div style={{color: muted, fontSize: brandSubSize, marginTop: 6, ...fontStyles.body}}>{String(chrome.brand_sub)}</div>
          ) : null}
        </div>
      </div>
      <div
        style={{
          position: 'absolute',
          right: inset + 20,
          top: pct(0.038, height) + pct(Number(typo.top_pad_percent || 5) / 100, height) + 8,
          border: `1px solid ${accentDim}`,
          padding: '6px 12px',
          color: accent,
          fontSize: Math.round(footerSize * 0.9),
          ...fontStyles.badge,
        }}
      >
        RECORD {new Date().getFullYear()}
      </div>

      {placement === 'above_card' ? (
        <div style={{position: 'absolute', left: pct(0.045, width) + 18, top: titleTop, maxWidth: width - inset - 40, color: textColor}}>
          <div style={{position: 'absolute', left: -18, top: 0, width: 2, height: pct(0.14, height), background: accentDim}} />
          {titleLines.map((line, i) => (
            <div key={i} style={{marginBottom: titleLineGap, ...(i < 2 ? roleFonts.title : roleFonts.subtitle)}}>
              {renderHighlighted(line, i < 2 ? titleSize : subSize, textColor, titleHi)}
            </div>
          ))}
          {draft.sub_title ? <div style={{fontSize: subSize, marginBottom: titleLineGap, ...roleFonts.subtitle}}>{draft.sub_title}</div> : null}
          {draft.sub_title2 ? <div style={{fontSize: subSize, color: hookColor, ...roleFonts.subtitle}}>{draft.sub_title2}</div> : null}
        </div>
      ) : null}

      <div
        style={{
          position: 'absolute',
          left: cardLeft,
          top: cardTop,
          width: cardRight - cardLeft,
          height: cardBottom - cardTop,
          background: cardColor,
          borderRadius: 0,
          overflow: 'hidden',
        }}
      >
        {includeHero && heroSrc ? (
          <div style={{position: 'absolute', left: cardInset, top: cardInset}}>
            <HeroImage
              src={heroSrc}
              width={innerWidth}
              height={innerHeight}
              frame={frame}
              fps={fps}
              durationInFrames={durationInFrames}
              effect={motionEffect}
              endScale={endScale}
              pan={pan}
            />
          </div>
        ) : null}
      </div>

      {placement === 'below_card' ? (
        <div style={{position: 'absolute', left: pct(0.045, width) + 18, top: cardBottom + 24, maxWidth: width - inset - 40, color: textColor}}>
          {titleLines.map((line, i) => (
            <div key={i} style={{marginBottom: titleLineGap}}>
              {renderHighlighted(line, i < 2 ? titleSize : subSize, textColor, titleHi)}
            </div>
          ))}
        </div>
      ) : null}

      {hasSummary ? (
        <div
          style={{
            position: 'absolute',
            left: summaryPanelLeft ?? '6%',
            right: summaryAlign === 'center' ? '6%' : undefined,
            width: summaryPanelWidth,
            top: summaryY - 12,
            padding: `12px 16px ${summaryPadBottom}px`,
            border: `2px solid ${accent}`,
            borderRadius: 10,
            background: 'rgba(7, 16, 28, 0.74)',
            overflow: 'hidden',
            textAlign: summaryAlign,
            ...roleFonts.summary,
          }}
        >
          {summaryHalos.map((halo, index) => (
            <div
              key={index}
              style={{
                position: 'absolute',
                left: halo.left,
                top: halo.top,
                width: halo.width,
                height: '90%',
                transform: 'translate(-50%, -50%)',
                borderRadius: '50%',
                background: 'radial-gradient(circle, rgba(75,228,255,0.28) 0%, transparent 68%)',
                opacity: halo.opacity,
                filter: 'blur(10px)',
                pointerEvents: 'none',
              }}
            />
          ))}
          {displayLines.map((line, i) => (
            <div
              key={i}
              style={{
                fontSize: summaryFontSize,
                color: summaryColor,
                marginBottom: i === displayLines.length - 1 ? 0 : summaryLineGap,
                lineHeight: 1.3,
                textShadow: '0 1px 4px rgba(0,0,0,0.35)',
                position: 'relative',
                display: summaryAlign === 'center' ? 'block' : 'inline-block',
                width: summaryAlign === 'center' ? '100%' : 'auto',
              }}
            >
              {renderHighlighted(line, summaryFontSize, summaryColor, accent)}
              {showCursor && i === displayLines.length - 1 ? (
                <span
                  style={{
                    display: 'inline-block',
                    width: 2,
                    height: summaryFontSize,
                    marginLeft: 2,
                    background: accent,
                    verticalAlign: 'text-bottom',
                  }}
                />
              ) : null}
            </div>
          ))}
        </div>
      ) : null}

      <div style={{position: 'absolute', left: pct(0.045, width), top: footerY, display: 'flex', alignItems: 'center', gap: 14}}>
        <div style={{width: 2, height: pct(0.1, height), background: accentDim}} />
        <div style={{fontSize: Math.round(footerSize * 0.9), color: muted, ...fontStyles.body}}>
          {String(chrome.footer_left || '快讯档案')}
        </div>
      </div>
    </AbsoluteFill>
  );
};
