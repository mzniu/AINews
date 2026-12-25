(function attachStoryClusterAnnotator(root) {
  'use strict';

  const LABELS = new Set(['same_event', 'related_event', 'different_event', 'uncertain']);
  const PAIR_FIELDS = new Set(['pair_id', 'left', 'right']);
  const ARTICLE_FIELDS = new Set(['id', 'title', 'summary', 'source', 'published_at']);

  function assertPublicPair(row, lineNumber) {
    if (!row || typeof row !== 'object' || Array.isArray(row)) {
      throw new Error(`line ${lineNumber} must be a JSON object`);
    }
    if (typeof row.pair_id !== 'string' || !row.pair_id.trim()) {
      throw new Error(`line ${lineNumber} has no pair_id`);
    }
    if (!row.left || !row.right || row.left.id !== 'A' || row.right.id !== 'B') {
      throw new Error(`line ${lineNumber} must contain blind articles A and B`);
    }
    for (const key of Object.keys(row)) {
      if (!PAIR_FIELDS.has(key)) throw new Error(`line ${lineNumber} contains hidden field ${key}`);
    }
    for (const article of [row.left, row.right]) {
      if (!article || typeof article !== 'object' || Array.isArray(article)) {
        throw new Error(`line ${lineNumber} article data must be an object`);
      }
      for (const key of Object.keys(article)) {
        if (!ARTICLE_FIELDS.has(key)) throw new Error(`line ${lineNumber} contains hidden field ${key}`);
      }
    }
  }

  function parseBlindJsonl(text) {
    const rows = [];
    const seen = new Set();
    for (const [index, line] of String(text).split(/\r?\n/).entries()) {
      if (!line.trim()) continue;
      let row;
      try {
        row = JSON.parse(line);
      } catch (error) {
        throw new Error(`line ${index + 1} has invalid JSON: ${error.message}`);
      }
      assertPublicPair(row, index + 1);
      if (seen.has(row.pair_id)) throw new Error(`duplicate pair_id ${row.pair_id}`);
      seen.add(row.pair_id);
      rows.push(row);
    }
    if (!rows.length) throw new Error('blind file contains no pairs');
    return rows;
  }

  function createAnnotation(pairId, label, annotatorId) {
    const normalizedAnnotator = String(annotatorId || '').trim();
    if (!normalizedAnnotator) throw new Error('annotator id is required');
    if (!LABELS.has(label)) throw new Error(`unsupported label ${label}`);
    if (typeof pairId !== 'string' || !pairId.trim()) throw new Error('pair_id is required');
    return { pair_id: pairId, annotator_id: normalizedAnnotator, label };
  }

  function parseAnnotationJsonl(text, knownPairIds, annotatorId) {
    const known = new Set(knownPairIds);
    const rows = [];
    const seen = new Set();
    for (const [index, line] of String(text).split(/\r?\n/).entries()) {
      if (!line.trim()) continue;
      let value;
      try {
        value = JSON.parse(line);
      } catch (error) {
        throw new Error(`line ${index + 1} has invalid JSON: ${error.message}`);
      }
      const row = createAnnotation(value.pair_id, value.label, value.annotator_id);
      if (!known.has(row.pair_id)) throw new Error(`unknown pair_id ${row.pair_id}`);
      if (seen.has(row.pair_id)) throw new Error(`duplicate pair_id ${row.pair_id}`);
      if (row.annotator_id !== String(annotatorId || '').trim()) {
        throw new Error(`progress contains a different annotator for ${row.pair_id}`);
      }
      seen.add(row.pair_id);
      rows.push(row);
    }
    return rows;
  }

  function serializeAnnotations(rows) {
    if (!Array.isArray(rows)) throw new Error('annotations must be an array');
    const normalized = rows.map((row) => createAnnotation(row.pair_id, row.label, row.annotator_id));
    const pairIds = new Set(normalized.map((row) => row.pair_id));
    if (pairIds.size !== normalized.length) throw new Error('duplicate pair_id in annotations');
    const annotatorIds = new Set(normalized.map((row) => row.annotator_id));
    if (annotatorIds.size > 1) throw new Error('annotations must belong to one annotator');
    return normalized.length ? `${normalized.map((row) => JSON.stringify(row)).join('\n')}\n` : '';
  }

  function storageKey(pairRows, annotatorId) {
    const source = JSON.stringify(pairRows);
    let hash = 2166136261;
    for (let index = 0; index < source.length; index += 1) {
      hash ^= source.charCodeAt(index);
      hash = Math.imul(hash, 16777619);
    }
    return `ainews-story-review-v1:${(hash >>> 0).toString(16)}:${String(annotatorId || '').trim()}`;
  }

  function shouldHandleShortcut(target) {
    if (!target) return true;
    if (target.isContentEditable) return false;
    const tagName = String(target.tagName || '').toUpperCase();
    if (tagName === 'TEXTAREA' || tagName === 'SELECT') return false;
    if (tagName !== 'INPUT') return true;
    return !new Set(['text', 'search', 'email', 'password', 'url', 'tel', 'number']).has(
      String(target.type || '').toLowerCase(),
    );
  }

  const api = {
    LABELS,
    createAnnotation,
    parseAnnotationJsonl,
    parseBlindJsonl,
    shouldHandleShortcut,
    serializeAnnotations,
    storageKey,
  };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.StoryClusterAnnotator = api;
}(typeof globalThis !== 'undefined' ? globalThis : this));
