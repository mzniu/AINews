export const DEFAULT_CARD_MOTION_END_SCALE = 1.22;
export const DEFAULT_CARD_MOTION_PAN = 0.7;
export const HERO_ENTRANCE_SEC = 0.4;

export const DEFAULT_CARD_MOTION_EFFECTS = [
  'zoom_in',
  'zoom_out',
  'pan_left',
  'pan_right',
  'pan_up',
  'pan_down',
  'zoom_in_left',
  'zoom_in_right',
  'zoom_in_up',
  'zoom_in_down',
] as const;

export type MotionEffect = (typeof DEFAULT_CARD_MOTION_EFFECTS)[number];

const easeOutQuad = (progress: number): number => 1 - (1 - progress) ** 2;

export const heroMotionAt = (
  t: number,
  duration: number,
  effect: string,
  endScale = DEFAULT_CARD_MOTION_END_SCALE,
  pan = DEFAULT_CARD_MOTION_PAN,
): {scale: number; offsetX: number; offsetY: number} => {
  // Entrance only. The held frame stays at full letterbox so the picture is not cropped.
  void endScale;
  void pan;
  if (duration <= 0 || t >= HERO_ENTRANCE_SEC) {
    return {scale: 1, offsetX: 0, offsetY: 0};
  }
  const progress = Math.max(0, Math.min(1, t / HERO_ENTRANCE_SEC));
  const ease = easeOutQuad(progress);
  const name = (effect || 'zoom_in').trim().toLowerCase();
  let start = 0.88;
  if (name === 'zoom_out') {
    start = 0.94;
  } else if (name.startsWith('zoom_in')) {
    start = 0.82;
  }
  return {scale: Math.min(1, start + (1 - start) * ease), offsetX: 0, offsetY: 0};
};

const hashString = (input: string): number => {
  let hash = 0;
  for (let i = 0; i < input.length; i++) {
    hash = (hash * 31 + input.charCodeAt(i)) | 0;
  }
  return Math.abs(hash);
};

export const pickCardMotionEffect = (
  effects: string[],
  seed: string,
  index: number,
): string => {
  const names = effects.filter((item) => item.trim());
  if (names.length === 0) {
    return 'zoom_in';
  }
  const idx = hashString(`${seed}:${index}`) % names.length;
  return names[idx];
};
