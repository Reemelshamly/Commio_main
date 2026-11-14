/* eslint-disable no-console */
/**
 *
 * Run with:  npx tsx src/lib/cv-coverage/cv-coverage.test.ts
 *
 * Coverage is only worth showing when it is honest, so these assertions cover
 * the three ways it can lie: matching on the interviewer's words instead of the
 * candidate's, counting generic CV vocabulary as evidence, and reporting items
 * as discussed when nothing in the CV supports them.
 */

import { buildCvCoverage, parseCvItems } from './index';
import type { TipsQAPair } from '../tips/types';

interface TestResult {
  name: string;
  passed: boolean;
  detail?: string;
}

const results: TestResult[] = [];

function assert(condition: boolean, name: string, detail?: string): void {
  results.push({ name, passed: condition, detail });
}

function assertEqual<T>(actual: T, expected: T, name: string): void {
  results.push({
    name,
    passed: actual === expected || JSON.stringify(actual) === JSON.stringify(expected),
    detail: `expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`,
  });
}

const CV_TEXT = `
Jane Doe
jane@example.com

Summary
Backend engineer focused on search and retrieval systems.

Experience
Senior Software Engineer, Acme Analytics (2022 - present)
• Built the retrieval platform serving 40M queries a day, with hybrid search and ranking.
• Ran the Kubernetes, Go, and Elasticsearch stack on the ingestion fleet.

Software Engineer, Northwind (2019 - 2022)
• Maintained the billing ingestion pipeline and cut p99 latency by 60%.

Projects
Project Atlas: an internal semantic search engine over 2M documents
• Used hybrid retrieval and reranking, cutting search latency in half.

Project Beacon: real-time fraud scoring service in Python

Skills
Python, Go, Kubernetes, Elasticsearch, Kafka, PostgreSQL, Model Training & Evaluation

Education
BSc Computer Science, University of Manchester

Certifications
AWS Certified Solutions Architect
`;

const QA_PAIRS: TipsQAPair[] = [
  {
    question_id: 'Q1',
    question_text: 'Tell me about your work at Acme Analytics.',
    question_start_time: 0,
    question_end_time: 8,
    answer: {
      start_time: 8,
      end_time: 30,
      segment_ids: [],
      text: 'At Acme Analytics I owned the retrieval platform that serves 40 million queries a day. We ran hybrid search on Elasticsearch and ranked results with a learned model.',
    },
  },
  {
    question_id: 'Q2',
    question_text: 'Walk me through a project you are proud of.',
    question_start_time: 30,
    question_end_time: 34,
    answer: {
      start_time: 34,
      end_time: 58,
      segment_ids: [],
      text: 'Atlas was my internal semantic search engine over two million documents. It used hybrid retrieval and reranking, and it cut search latency in half.',
    },
  },
  {
    question_id: 'Q3',
    question_text: 'What is your greatest weakness?',
    question_start_time: 58,
    question_end_time: 62,
    answer: {
      start_time: 62,
      end_time: 74,
      segment_ids: [],
      text: 'I used to over-engineer things early on, so I now start with the simplest design that meets the requirement.',
    },
  },
];

const coverage = buildCvCoverage('session-test', CV_TEXT, QA_PAIRS);

function itemFor(kind: string, contains: string) {
  return coverage.items.find((item) => item.kind === kind && item.detail.includes(contains));
}

// 1. Parsing produces section items across the CV
const parsed = parseCvItems(CV_TEXT);
assertEqual(parsed.filter((item) => item.kind === 'experience').length, 2, 'two experience items');
assertEqual(parsed.filter((item) => item.kind === 'project').length, 2, 'two project items');
assert(
  parsed.filter((item) => item.kind === 'skill').length === 7,
  'seven skills parsed',
  `got ${parsed.filter((item) => item.kind === 'skill').length}`
);
assertEqual(parsed.filter((item) => item.kind === 'education').length, 1, 'one education item');
assert(
  !parsed.some((item) => item.detail.includes('Summary') || item.detail.includes('jane@example')),
  'sections after the CV body are not swallowed into the last section'
);
assert(
  parsed.find((item) => item.kind === 'project')?.label === 'Project Atlas',
  'project label is the project name',
  parsed.find((item) => item.kind === 'project')?.label
);

const flattenedCv = [
  'Reem ElShamly | Cairo, Egypt Education BSc Computer Science, AI Major, AASTMT University',
  'Experience AI Engineer Intern | ValleySoft • Built LLM-powered applications with LangChain and LangGraph.',
  'Projects AI Research Paper Assistant – RAG • Built a RAG pipeline with Sentence Transformers and FAISS.',
  'Technical Skills Python, LangChain, LangGraph, RAG, FastAPI',
].join(' ');
const flattenedItems = parseCvItems(flattenedCv);
assert(
  flattenedItems.some(
    (item) => item.kind === 'project' && item.detail.includes('AI Research Paper Assistant')
  ),
  'section headings and bullets are recovered from flattened PDF text',
  JSON.stringify(flattenedItems)
);
assertEqual(
  flattenedItems.filter((item) => item.kind === 'project').length,
  1,
  'flattened project entry is recovered once'
);
assert(
  flattenedItems.some((item) => item.kind === 'skill' && item.detail === 'LangChain'),
  'skills are recovered from flattened PDF text'
);

const shortNamedCoverage = buildCvCoverage(
  'session-short-names',
  'Projects\nProvident Vehicle Detection at Night (PVDN)\nAI Travel Agent – LLM-Based Travel Assistant\nSkills\nRAG, Large Language Models (LLMs)',
  [
    {
      question_id: 'Q1',
      question_text: 'Which projects and methods have you worked on?',
      question_start_time: 0,
      question_end_time: 5,
      answer: {
        start_time: 5,
        end_time: 12,
        segment_ids: [],
        text: 'I used RAG in my PVDN project and worked with LLMs.',
      },
    },
  ]
);
assert(
  shortNamedCoverage.items.find((item) => item.kind === 'skill' && item.label === 'RAG')
    ?.covered === true,
  'short RAG skill terms match when spoken'
);
assert(
  shortNamedCoverage.items.find((item) => item.kind === 'project' && item.label.includes('PVDN'))
    ?.covered === true,
  'distinctive project acronyms match when spoken'
);
assert(
  shortNamedCoverage.items.some((item) => item.kind === 'skill' && item.covered),
  'plural CV acronyms match their spoken singular form'
);
assert(
  shortNamedCoverage.items.find(
    (item) => item.kind === 'project' && item.label.includes('AI Travel Agent')
  )?.covered === false,
  'a general LLM mention does not mark an LLM project as discussed'
);

// 2. Discussed items are covered and carry their evidence
const acme = itemFor('experience', 'Acme Analytics');
assert(acme !== undefined, 'Acme Analytics experience item exists');
assert(acme?.covered === true, 'Acme Analytics experience is covered');
assertEqual(acme?.question_id, 'Q1', 'Acme Analytics maps to the answer that discussed it');
assert(acme?.answer_start === 8, 'answer_start is carried for seeking');
assert((acme?.matched_terms.length ?? 0) >= 3, 'Acme match reports matched terms');
assert(
  (acme?.matched_terms ?? []).includes('retrieval'),
  'matching term is the distinctive one, not a generic word',
  JSON.stringify(acme?.matched_terms)
);

const atlas = itemFor('project', 'Atlas');
assert(atlas?.covered === true, 'Atlas project is covered');
assertEqual(atlas?.question_id, 'Q2', 'Atlas maps to Q2');
assert((atlas?.matched_terms ?? []).includes('semantic'), 'Atlas matched on "semantic"');
assert(
  (atlas?.matched_terms ?? []).every((term) => term !== 'project' && term !== 'engineer'),
  'generic CV words are never reported as evidence'
);

// 3. Undiscussed items are reported as such, with no fabricated evidence
const beacon = itemFor('project', 'Beacon');
assert(beacon !== undefined, 'Beacon project item exists');
assertEqual(beacon?.covered, false, 'Beacon was never discussed');
assertEqual(beacon?.question_id, null, 'uncovered item has no question');
assertEqual(beacon?.answer_excerpt, null, 'uncovered item has no excerpt');

const northwind = itemFor('experience', 'Northwind');
assertEqual(northwind?.covered, false, 'Northwind experience was never discussed');

const kafka = coverage.items.find((item) => item.kind === 'skill' && item.detail === 'Kafka');
assertEqual(kafka?.covered, false, 'Kafka was never mentioned');
const postgres = coverage.items.find(
  (item) => item.kind === 'skill' && item.detail === 'PostgreSQL'
);
assertEqual(postgres?.covered, false, 'PostgreSQL was never mentioned');
const aws = coverage.items.find(
  (item) => item.kind === 'certification' && item.detail.includes('AWS')
);
assertEqual(aws?.covered, false, 'AWS certification was never mentioned');
const kubernetes = coverage.items.find(
  (item) => item.kind === 'skill' && item.detail === 'Kubernetes'
);
assertEqual(kubernetes?.covered, false, 'Kubernetes appears in the CV only, not the answers');

// 4. The interviewer's question alone is never evidence
const interviewerOnly = buildCvCoverage('session-q', CV_TEXT, [
  {
    question_id: 'Q1',
    question_text: 'Tell me about Northwind billing and the fraud scoring service.',
    question_start_time: 0,
    question_end_time: 5,
    answer: {
      start_time: 5,
      end_time: 9,
      segment_ids: [],
      text: 'I mostly worked on internal tooling and documentation that quarter.',
    },
  },
]);
assertEqual(
  interviewerOnly.items.find((item) => item.detail.includes('Northwind'))?.covered,
  false,
  'an item named only by the interviewer is not marked discussed'
);
assertEqual(
  interviewerOnly.items.find((item) => item.detail.includes('Beacon'))?.covered,
  false,
  'project named only by the interviewer is not marked discussed'
);

// 5. Empty answers never match anything
const silent = buildCvCoverage('session-s', CV_TEXT, [
  {
    question_id: 'Q1',
    question_text: 'Tell me about Acme Analytics.',
    question_start_time: 0,
    question_end_time: 5,
    answer: { start_time: 5, end_time: 9, segment_ids: [], text: '   ' },
  },
]);
assert(
  silent.items.every((item) => !item.covered),
  'no CV item is covered when the candidate said nothing'
);

// 5b. Short technology names still count when the candidate names them
const toolsSpoken = buildCvCoverage('session-go', CV_TEXT, [
  {
    question_id: 'Q1',
    question_text: 'Which stack do you use?',
    question_start_time: 0,
    question_end_time: 4,
    answer: {
      start_time: 4,
      end_time: 14,
      segment_ids: [],
      text: 'Mostly Python and Go, with Kubernetes for deployment.',
    },
  },
]);
for (const skill of ['Python', 'Go', 'Kubernetes']) {
  assertEqual(
    toolsSpoken.items.find((item) => item.detail === skill)?.covered,
    true,
    `${skill} is covered when the candidate names it`
  );
}
assertEqual(
  toolsSpoken.items.find((item) => item.detail === 'Kafka')?.covered,
  false,
  'Kafka stays uncovered when only Python, Go, and Kubernetes are named'
);

// 6. A session without a CV is explicitly unavailable, not 0% covered
const noCv = buildCvCoverage('session-none', '   ', QA_PAIRS);
assertEqual(noCv.available, false, 'no CV → available = false');
assert(noCv.reason !== undefined, 'no CV → reason explains why');
assertEqual(noCv.items.length, 0, 'no CV → no items');

// 7. Summary and ratio are consistent with the items, and generic items are
// counted separately instead of being guessed at
const generic = coverage.items.filter((item) => item.generic);
const judged = coverage.items.filter((item) => !item.generic);
const discussed = judged.filter((item) => item.covered).length;
assertEqual(coverage.summary.discussed, discussed, 'summary.discussed matches the items');
assertEqual(coverage.summary.total, judged.length, 'summary.total counts judged items');
assertEqual(
  coverage.summary.not_discussed,
  judged.length - discussed,
  'summary.not_discussed matches the items'
);
assertEqual(coverage.summary.not_judged, generic.length, 'summary.not_judged counts generic items');
assertEqual(
  coverage.summary.total + coverage.summary.not_judged,
  coverage.items.length,
  'judged and unjudged items account for every parsed item'
);
assertEqual(
  coverage.coverage_ratio,
  Number((discussed / judged.length).toFixed(3)),
  'coverage_ratio is the discussed share of judged items'
);
assertEqual(coverage.summary.by_kind.project?.discussed, 1, 'project breakdown counts Atlas only');
assert(
  (coverage.summary.by_kind.experience?.discussed ?? 0) === 1,
  'experience breakdown counts Acme only'
);

// 7b. An item written only in shared field vocabulary is unjudged, not "not discussed"
const sharedVocabulary = coverage.items.find(
  (item) => item.detail === 'Model Training & Evaluation'
);
assertEqual(sharedVocabulary?.generic, true, 'shared field vocabulary marks the item unjudgeable');
assertEqual(sharedVocabulary?.covered, false, 'an unjudgeable item is not reported as discussed');
assertEqual(
  sharedVocabulary?.answer_excerpt ?? null,
  null,
  'an unjudgeable item carries no fabricated evidence'
);

// 8. Scores are bounded and covered items score above uncovered ones
assert(
  coverage.items.every((item) => item.score >= 0 && item.score <= 1),
  'every score is within 0–1'
);
assert((acme?.score ?? 0) > (northwind?.score ?? 1), 'a covered item outscores an uncovered one');

// ─── Report ───────────────────────────────────────────────────────────────

const passed = results.filter((r) => r.passed).length;
const failed = results.filter((r) => !r.passed).length;

console.log('\n========================================');
console.log('  CV Coverage Matching Results');
console.log('========================================');
console.log(`Total: ${results.length}  |  Passed: ${passed}  |  Failed: ${failed}`);
console.log('');

if (failed > 0) {
  console.log('--- Failures ---');
  results
    .filter((r) => !r.passed)
    .forEach((r) => {
      console.log(`  ✗ ${r.name}`);
      if (r.detail) console.log(`    ${r.detail}`);
    });
  console.log('');
}

console.log('--- Coverage items ---');
for (const item of coverage.items) {
  console.log(
    `  [${item.covered ? 'x' : ' '}] ${item.kind.padEnd(13)} ${item.label}` +
      `  (score ${item.score}, ${item.matched_terms.join(', ') || 'no match'})`
  );
}

if (failed > 0) {
  process.exit(1);
}
