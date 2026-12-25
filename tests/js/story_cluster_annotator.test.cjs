const test = require('node:test');
const assert = require('node:assert/strict');

const annotator = require('../../static/js/story_cluster_annotator.js');

const validPair = {
  pair_id: 'review-001',
  left: { id: 'A', title: '标题甲', summary: '摘要甲', source: '媒体甲', published_at: '2026-12-19T08:00:00' },
  right: { id: 'B', title: '标题乙', summary: '摘要乙', source: '媒体乙', published_at: '2026-12-19T09:00:00' },
};

test('parses blind JSONL and keeps visible article content', () => {
  const rows = annotator.parseBlindJsonl(`${JSON.stringify(validPair)}\n`);

  assert.equal(rows.length, 1);
  assert.equal(rows[0].left.title, '标题甲');
});

test('rejects duplicate pair ids and machine or grouping metadata', () => {
  assert.throws(
    () => annotator.parseBlindJsonl(`${JSON.stringify(validPair)}\n${JSON.stringify(validPair)}`),
    /duplicate pair_id/,
  );
  assert.throws(
    () => annotator.parseBlindJsonl(`${JSON.stringify({ ...validPair, predicted_action: 'auto_match' })}`),
    /hidden field/,
  );
});

test('validates labels and exports only one annotator’s human decisions', () => {
  const decision = annotator.createAnnotation('review-001', 'related_event', 'editor-1');

  assert.deepEqual(decision, {
    pair_id: 'review-001',
    annotator_id: 'editor-1',
    label: 'related_event',
  });
  assert.throws(() => annotator.createAnnotation('review-001', 'auto_match', 'editor-1'), /unsupported label/);
  assert.throws(() => annotator.createAnnotation('review-001', 'same_event', ' '), /annotator id/);
});

test('loads saved progress only for known pairs and the selected annotator', () => {
  const rows = annotator.parseAnnotationJsonl(
    `${JSON.stringify({ pair_id: 'review-001', annotator_id: 'editor-1', label: 'same_event' })}\n`,
    ['review-001'],
    'editor-1',
  );

  assert.equal(rows[0].label, 'same_event');
  assert.throws(
    () => annotator.parseAnnotationJsonl(
      `${JSON.stringify({ pair_id: 'review-001', annotator_id: 'editor-2', label: 'same_event' })}`,
      ['review-001'],
      'editor-1',
    ),
    /different annotator/,
  );
});

test('keyboard shortcuts work outside editable fields, including after loading a file', () => {
  assert.equal(annotator.shouldHandleShortcut({ tagName: 'INPUT', type: 'file' }), true);
  assert.equal(annotator.shouldHandleShortcut({ tagName: 'INPUT', type: 'text' }), false);
  assert.equal(annotator.shouldHandleShortcut({ tagName: 'TEXTAREA' }), false);
  assert.equal(annotator.shouldHandleShortcut({ tagName: 'DIV', isContentEditable: true }), false);
  assert.equal(annotator.shouldHandleShortcut({ tagName: 'BUTTON' }), true);
});

test('progress storage keys change when article content changes', () => {
  const first = annotator.storageKey([validPair], 'editor-1');
  const changedPair = { ...validPair, left: { ...validPair.left, title: 'Changed title' } };

  assert.notEqual(annotator.storageKey([changedPair], 'editor-1'), first);
  assert.notEqual(annotator.storageKey([validPair], 'editor-2'), first);
});

test('serialized progress can be parsed back without losing partial decisions', () => {
  const rows = [
    annotator.createAnnotation('review-001', 'same_event', 'editor-1'),
    annotator.createAnnotation('review-002', 'uncertain', 'editor-1'),
  ];
  const serialized = annotator.serializeAnnotations(rows);

  assert.deepEqual(
    annotator.parseAnnotationJsonl(serialized, ['review-001', 'review-002'], 'editor-1'),
    rows,
  );
  assert.equal(serialized.endsWith('\n'), true);
});
