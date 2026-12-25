/**
 * Bundled OFL fonts for offline Remotion renders (no @remotion/google-fonts fetch).
 */
import '@fontsource/noto-sans-sc/chinese-simplified-400.css';
import '@fontsource/noto-sans-sc/chinese-simplified-700.css';
import '@fontsource/noto-serif-sc/chinese-simplified-500.css';

export type MediaFontRole = 'title' | 'subtitle' | 'summary';

export type MediaFontFace = {
  id: string;
  family: string;
  src: string;
  weight?: number;
  style?: string;
};

const DEFAULT_IDS: Record<MediaFontRole, string> = {
  title: 'noto_sans_sc_bold',
  subtitle: 'noto_sans_sc_bold',
  summary: 'noto_sans_sc',
};

/** Built-in ids loaded via @fontsource or system stack */
const CJK_FALLBACK = ', "Noto Sans SC", "Microsoft YaHei", sans-serif';

/** Latin-only bundled faces: stack CJK fallbacks for mixed source labels. */
const LATIN_LABEL_FONT_IDS = new Set(['space_grotesk']);

const STYLES: Record<string, {fontFamily: string; fontWeight: number}> = {
  noto_sans_sc: {fontFamily: '"Noto Sans SC", "Microsoft YaHei", sans-serif', fontWeight: 400},
  noto_sans_sc_bold: {fontFamily: '"Noto Sans SC", "Microsoft YaHei", sans-serif', fontWeight: 700},
  noto_serif_sc: {fontFamily: '"Noto Serif SC", "Songti SC", serif', fontWeight: 500},
  msyh: {fontFamily: '"Microsoft YaHei", "PingFang SC", sans-serif', fontWeight: 400},
  msyhbd: {fontFamily: '"Microsoft YaHei", "PingFang SC", sans-serif', fontWeight: 700},
  simhei: {fontFamily: 'SimHei, "Microsoft YaHei", sans-serif', fontWeight: 400},
  space_grotesk: {
    fontFamily: `"Space Grotesk"${CJK_FALLBACK}`,
    fontWeight: 600,
  },
};

const withCjkFallback = (fontId: string, style: {fontFamily: string; fontWeight: number}) => {
  if (!LATIN_LABEL_FONT_IDS.has(fontId) || style.fontFamily.includes('Noto Sans SC')) {
    return style;
  }
  return {...style, fontFamily: `${style.fontFamily}${CJK_FALLBACK}`};
};

const faceStyle = (face: MediaFontFace) => ({
  fontFamily: `"${face.family}"`,
  fontWeight: face.weight ?? 400,
});

export const fontStyleForId = (
  fontId: string | undefined,
  role: MediaFontRole,
  faces?: MediaFontFace[],
): {fontFamily: string; fontWeight: number} => {
  const key = (fontId || '').trim() || DEFAULT_IDS[role];
  const injected = faces?.find((f) => f.id === key);
  if (injected) {
    return withCjkFallback(key, faceStyle(injected));
  }
  const style = STYLES[key] || STYLES[DEFAULT_IDS[role]];
  return withCjkFallback(key, style);
};

export const typographyFontStyles = (
  typography?: Record<string, number | string | undefined>,
  faces?: MediaFontFace[],
) => {
  const typo = typography || {};
  return {
    title: fontStyleForId(typo.title_font_id as string | undefined, 'title', faces),
    subtitle: fontStyleForId(typo.subtitle_font_id as string | undefined, 'subtitle', faces),
    summary: fontStyleForId(typo.summary_font_id as string | undefined, 'summary', faces),
  };
};
