/* eslint-disable no-console */
/**
 *
 * Run with:  npx tsx src/lib/cv-coverage/cv-coverage.real-data.ts
 *
 * Validates the matcher against the real recorded session in the local cache:
 * a genuine CV and the genuine transcript of an interview about something else.
 *
 * That pairing is the harshest available check. Every CV item here SHOULD come
 * back as not discussed, so any item reported as covered is a false positive
 * from generic vocabulary both texts happen to share ("model", "deployment",
 * "training"), and any covered item pointing at a real answer is a false match.
 * The unit test covers the shape of the matcher; this covers its precision on
 * real prose.
 */

import * as fs from 'fs';
import * as path from 'path';

import { buildCvCoverage } from './index';
import type { TipsQAPairsOutput } from '../tips/types';

const SESSION_ID = 'c9f4bc9f-ad89-40f4-a895-70d62690d76c';
const SESSION_DIR = path.resolve(__dirname, '../../../.tips-cache/sessions', SESSION_ID);

if (!fs.existsSync(SESSION_DIR)) {
  console.log(`\nSkipped: no cached session at ${SESSION_DIR}`);
  console.log('Record an interview first, then re-run this validation.');
  process.exit(0);
}

const cvText = fs.readFileSync(path.join(SESSION_DIR, 'cv_raw.txt'), 'utf-8');
const qaPairs = (
  JSON.parse(
    fs.readFileSync(path.join(SESSION_DIR, 'tips_output', 'qa_pairs.json'), 'utf-8')
  ) as TipsQAPairsOutput
).qa_pairs;

const coverage = buildCvCoverage(SESSION_ID, cvText, qaPairs);

const covered = coverage.items.filter((item) => item.covered);
const substantive = covered.filter((item) => item.kind !== 'skill');
const generic = coverage.items.filter((item) => item.generic);

console.log('\n========================================');
console.log('  CV Coverage — real recorded session');
console.log('========================================');
console.log(`Session:  ${SESSION_ID}`);
console.log(`CV chars: ${cvText.length}   Q&A pairs: ${qaPairs.length}`);
console.log(
  `Parsed:   ${coverage.items.length} items (${coverage.summary.total} judged, ${coverage.summary.not_judged} unjudgeable)`
);
console.log(
  `Coverage: ${Math.round(coverage.coverage_ratio * 100)}% (${coverage.summary.discussed} discussed, ${coverage.summary.not_discussed} not discussed)`
);
console.log('');

console.log('--- Reported as discussed ---');
if (covered.length === 0) {
  console.log('  (none)');
}
for (const item of covered) {
  console.log(`  ${item.kind.padEnd(12)} ${item.label}`);
  console.log(`              score ${item.score} via [${item.matched_terms.join(', ')}]`);
  if (item.question) console.log(`              Q: ${item.question}`);
  if (item.answer_excerpt) console.log(`              A: ${item.answer_excerpt.slice(0, 110)}…`);
}

console.log('\n--- Personal claims (experience, projects, education) ---');
for (const item of coverage.items.filter((i) => i.kind !== 'skill')) {
  console.log(`  [${item.covered ? 'x' : ' '}] ${item.kind.padEnd(12)} ${item.label.slice(0, 64)}`);
}

console.log('\n--- Per-kind breakdown ---');
for (const [kind, counts] of Object.entries(coverage.summary.by_kind)) {
  console.log(`  ${kind.padEnd(12)} ${counts.discussed}/${counts.total}`);
}

let failed = 0;
function check(condition: boolean, name: string, detail?: string): void {
  if (!condition) {
    failed += 1;
    console.log(`  ✗ ${name}${detail ? ` — ${detail}` : ''}`);
  }
}

console.log('\n--- Assertions ---');
// The interview is about a different candidate's career entirely: a senior ML
// systems role versus a student CV of course projects. No experience, project,
// or education entry can honestly come back as discussed.
check(
  substantive.length === 0,
  'no experience, project, or education item is reported as discussed',
  substantive.map((i) => `${i.kind}: ${i.label}`).join(' | ')
);
check(
  coverage.summary.discussed <= 2,
  'at most a couple of skills are reported as discussed',
  coverage.items
    .filter((i) => i.covered)
    .map((i) => i.label)
    .join(' | ')
);
check(
  covered.every((item) =>
    item.matched_terms.every((term) =>
      (item.answer_excerpt ?? '').toLowerCase().includes(term.toLowerCase())
    )
  ),
  'every reported match cites an answer that actually contains the matched term',
  covered
    .filter(
      (item) =>
        !item.matched_terms.every((term) =>
          (item.answer_excerpt ?? '').toLowerCase().includes(term.toLowerCase())
        )
    )
    .map((i) => i.label)
    .join(' | ')
);
check(generic.length > 0, 'shared field vocabulary is excluded as unjudgeable');
check(
  generic.every((item) => !item.covered && item.answer_excerpt === null),
  'an unjudgeable item never claims evidence'
);
check(
  coverage.summary.total + coverage.summary.not_judged === coverage.items.length,
  'every parsed item is either judged or unjudgeable'
);

// Parsing: this CV has 1 education entry, 2 roles, 4 projects, and a long
// technical skills list. Getting these wrong was the first real-data finding.
check(
  coverage.summary.by_kind.experience?.total === 2,
  'two experience entries parsed',
  `${coverage.summary.by_kind.experience?.total}`
);
check(
  coverage.summary.by_kind.project?.total === 4,
  'four projects parsed',
  `${coverage.summary.by_kind.project?.total}`
);
check(
  coverage.summary.by_kind.education?.total === 1,
  'one education entry parsed',
  `${coverage.summary.by_kind.education?.total}`
);
check(
  (coverage.summary.by_kind.skill?.total ?? 0) >= 40,
  'the technical skills list is parsed',
  `${coverage.summary.by_kind.skill?.total}`
);
check(
  !coverage.items.some((item) => item.kind === 'skill' && /^soft/i.test(item.label)),
  'the soft skills section is not mistaken for technical skills'
);
check(
  coverage.items
    .filter((item) => item.kind === 'project')
    .every((item) => item.detail.split(/\s+/).length >= 10),
  'each project keeps its description bullets'
);

console.log(
  failed === 0 ? 'All real-data assertions passed.' : `\n${failed} real-data assertion(s) failed.`
);
if (failed > 0) process.exit(1);
