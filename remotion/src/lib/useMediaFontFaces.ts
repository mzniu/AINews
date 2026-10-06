import {useEffect, useState} from 'react';
import {continueRender, delayRender, staticFile} from 'remotion';
import type {MediaFontFace} from './mediaFonts';

export const useMediaFontFaces = (faces?: MediaFontFace[]): void => {
  const [handle] = useState(() => delayRender('media-font-faces'));

  useEffect(() => {
    const list = faces?.filter((f) => f.src && f.family) ?? [];
    if (!list.length) {
      continueRender(handle);
      return;
    }

    const styleEl = document.createElement('style');
    styleEl.setAttribute('data-ainews-fonts', '1');
    const rules = list.map((face) => {
      const url = staticFile(face.src.replace(/^\//, ''));
      const family = face.family.replace(/"/g, '\\"');
      return `@font-face{font-family:"${family}";src:url("${url}") format("truetype");font-weight:${face.weight ?? 400};font-style:${face.style ?? 'normal'};font-display:swap;}`;
    });
    styleEl.textContent = rules.join('\n');
    document.head.appendChild(styleEl);

    const loads = list.map((face) =>
      document.fonts.load(`${face.weight ?? 400} 32px "${face.family}"`).catch(() => undefined),
    );
    Promise.all(loads).finally(() => {
      continueRender(handle);
    });

    return () => {
      styleEl.remove();
    };
  }, [faces, handle]);
};
