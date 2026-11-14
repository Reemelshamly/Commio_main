/**
 * CV ↔ transcript coverage matching.
 *
 * TIPS never sees the CV, so nothing in the content pipeline can say which CV
 * items were discussed. This matcher closes that gap deterministically: it
 * parses the uploaded CV into section items (the same section-based records the
 * backend profile extractor produces) and checks each item against the
 * candidate's answers in `qa_pairs.json`.
 *
 * Matching is lexical and explainable by design — every covered item reports
 * the terms that matched and the answer it matched in, so the report can point
 * at evidence rather than assert a conclusion.
 */

import type { TipsQAPair } from '../tips/types';
import type { CvCoverage, CvCoverageItem, CvItemKind, CvSourceItem } from './types';

/** Long CVs are truncated: the tail is contact details and references. */
const MAX_ITEMS = 120;
const EXCERPT_CHARS = 220;
const MAX_LABEL_CHARS = 80;

const SECTION_KINDS: Array<{ kind: CvItemKind; headings: string[] }> = [
  {
    kind: 'experience',
    headings: [
      'experience',
      'workexperience',
      'professionalexperience',
      'employment',
      'employmenthistory',
      'careerhistory',
      'workhistory',
    ],
  },
  { kind: 'project', headings: ['projects', 'selectedprojects', 'personalprojects', 'portfolio'] },
  {
    kind: 'skill',
    headings: [
      'skills',
      'technicalskills',
      'technologies',
      'techstack',
      'tools',
      'stack',
      'competencies',
      'languages',
    ],
  },
  { kind: 'education', headings: ['education', 'academicbackground', 'academics'] },
  { kind: 'certification', headings: ['certifications', 'certificates', 'licenses', 'licences'] },
  {
    kind: 'achievement',
    headings: ['achievements', 'awards', 'honors', 'honours', 'accomplishments'],
  },
];

const EXIT_HEADINGS = new Set([
  'summary',
  'profile',
  'about',
  'aboutme',
  'objective',
  'contact',
  'contacts',
  'references',
  'personaldetails',
  'personalinformation',
  'additionalinformation',
  'interests',
  'hobbies',
  'publications',
  'softskills',
  'softskill',
  'personalskills',
]);

/**
 * Words that appear in almost any CV and almost any interview answer. Counting
 * them would mark every item as discussed, so they are never evidence.
 */
const STOPWORDS = new Set([
  'about',
  'above',
  'after',
  'again',
  'against',
  'also',
  'among',
  'and',
  'any',
  'are',
  'because',
  'been',
  'being',
  'below',
  'between',
  'both',
  'but',
  'can',
  'did',
  'does',
  'doing',
  'done',
  'during',
  'each',
  'few',
  'for',
  'from',
  'further',
  'had',
  'has',
  'have',
  'having',
  'her',
  'here',
  'hers',
  'him',
  'his',
  'how',
  'into',
  'its',
  'itself',
  'just',
  'more',
  'most',
  'not',
  'now',
  'off',
  'once',
  'only',
  'other',
  'our',
  'ours',
  'out',
  'over',
  'own',
  'same',
  'she',
  'should',
  'some',
  'such',
  'than',
  'that',
  'the',
  'their',
  'theirs',
  'them',
  'then',
  'there',
  'these',
  'they',
  'this',
  'those',
  'through',
  'too',
  'under',
  'until',
  'very',
  'was',
  'were',
  'what',
  'when',
  'where',
  'which',
  'while',
  'who',
  'whom',
  'why',
  'will',
  'with',
  'would',
  'you',
  'your',
  'yours',
]);

/**
 * Words that describe CV structure or generic engineering activity, plus the
 * vocabulary every interview in a field shares with every CV in it.
 *
 * This second group is what keeps a false positive out of the report: a real
 * recorded interview against a real CV reported "Machine Learning Fundamentals"
 * and "Deployment & Integration" as discussed purely because both texts say
 * "machine", "learning", and "deployment". A CV entry made only of these words
 * cannot be judged, so it is reported as unjudged rather than as evidence.
 */
const GENERIC_TERMS = new Set([
  'ability',
  'across',
  'accuracy',
  'analytics',
  'analysis',
  'application',
  'applications',
  'automated',
  'automation',
  'big',
  'built',
  'candidate',
  'company',
  'computer',
  'contributor',
  'data',
  'dataset',
  'datasets',
  'deep',
  'deploy',
  'deployment',
  'developed',
  'development',
  'duties',
  'engineer',
  'engineering',
  'evaluate',
  'evaluation',
  'experience',
  'expertise',
  'feature',
  'features',
  'helped',
  'integrated',
  'integration',
  'large',
  'learning',
  'machine',
  'model',
  'modeling',
  'models',
  'monitor',
  'monitoring',
  'neural',
  'network',
  'networks',
  'performance',
  'pipeline',
  'pipelines',
  'production',
  'solution',
  'solutions',
  'system',
  'systems',
  'train',
  'trained',
  'training',
  'vision',
  'implement',
  'implemented',
  'involved',
  'knowledge',
  'led',
  'level',
  'maintained',
  'maintenance',
  'managed',
  'manager',
  'member',
  'mentor',
  'mentored',
  'organization',
  'own',
  'owned',
  'position',
  'product',
  'products',
  'project',
  'projects',
  'responsible',
  'role',
  'roles',
  'skilled',
  'skills',
  'strong',
  'supervised',
  'support',
  'supported',
  'team',
  'teams',
  'technical',
  'technologies',
  'tools',
  'using',
  'work',
  'worked',
  'working',
  'year',
  'years',
]);

/** Short tokens that are still meaningful technology names. */
const SHORT_TECH_TERMS = new Set([
  'ai',
  'ml',
  'js',
  'ts',
  'go',
  'ci',
  'cd',
  'nlp',
  'llm',
  'sql',
  'gpu',
  'api',
  'aws',
  'gcp',
  'k8s',
  'ui',
  'ux',
  'db',
  'vm',
  'os',
  'qa',
  'cnn',
  'rnn',
  'gan',
  'rag',
  'xai',
  'ocr',
  'pvdn',
]);

const DISTINCTIVE_CV_NAME_TERMS = new Set(['pvdn']);

const MIN_TOKEN_LENGTH = 3;

/** A description line longer than this cannot be an entry header. */
const MAX_ENTRY_HEADER_CHARS = 80;
/** Bullet glyphs the PDF/DOCX extractors emit in front of a description line. */
const BULLET_PREFIX = /^[\s\-*•‣·▪◦–—]+/;
/** A line ending without sentence punctuation continues onto the next line. */
const SENTENCE_END = /[.;:!?]$/;
const INLINE_CV_HEADINGS = [
  'Professional Experience',
  'Work Experience',
  'Employment History',
  'Academic Background',
  'Selected Projects',
  'Personal Projects',
  'Technical Skills',
  'Soft Skills',
  'Certifications',
  'Achievements',
  'Education',
  'Experience',
  'Projects',
  'Skills',
  'Summary',
  'Profile',
  'Objective',
  'References',
];

function normalizeHeading(line: string): string {
  return line.toLowerCase().replace(/[^a-z]/g, '');
}

interface CvLine {
  text: string;
  /** True when the source line carried a bullet, i.e. describes the entry above it. */
  bulleted: boolean;
  /** True when the line ends mid-sentence and continues on the next line. */
  wrapped: boolean;
}

function splitLines(text: string): CvLine[] {
  const headingPattern = new RegExp(
    `(?<![A-Za-z])(${INLINE_CV_HEADINGS.join('|')})(?=[ \\t])`,
    'g'
  );
  const normalized = text
    .replace(/[•‣▪◦]/g, '\n• ')
    .replace(/([.!?])\s+(?=[A-Z][A-Za-z0-9/+().&' -]{1,70}\s*(?:\||[–—-])\s)/g, '$1\n')
    .replace(headingPattern, '\n$1\n');

  return normalized
    .split(/[\r\n]+/)
    .map((raw) => raw.trim())
    .filter((raw) => raw.length > 0)
    .map((raw) => {
      const bulleted = BULLET_PREFIX.test(raw);
      return {
        text: raw.replace(BULLET_PREFIX, '').trim(),
        bulleted,
        wrapped: !SENTENCE_END.test(raw.trim()),
      };
    })
    .filter((line) => line.text.length > 0);
}

function toLabel(text: string): string {
  const firstClause = text.split(/[:|—–·]/)[0]?.trim() || text;
  const label = firstClause.length > 0 ? firstClause : text;
  return label.length > MAX_LABEL_CHARS ? `${label.slice(0, MAX_LABEL_CHARS - 1)}…` : label;
}

/** "(NLP)" is the same skill as "NLP"; wrapping in brackets is not content. */
function cleanSkillName(skill: string): string {
  return skill
    .replace(/^[\s([]+/, '')
    .replace(/[\s)\]]+$/, '')
    .trim();
}

function splitSkillList(line: string): string[] {
  return line
    .split(/[,;|•·]/)
    .map((entry) => cleanSkillName(entry))
    .filter((entry) => /[a-z0-9]/i.test(entry));
}

/**
 * Does this line start a new CV entry, or describe the one above it?
 *
 * A real CV writes an entry header (employer, project name) and then describes
 * it, usually as bullets. Wrapped PDFs put a bullet's tail on its own line,
 * which reads as a sentence that never ends. Both signals say "this belongs to
 * the entry above"; only a short standalone line after a finished one reads as
 * the next header.
 */
function startsNewEntry(line: CvLine, previous: CvLine | undefined, first: boolean): boolean {
  if (first) return true;
  if (line.bulleted) return false;
  if (previous?.bulleted && previous.wrapped) return false;
  if (!line.bulleted && !line.wrapped && line.text.length > MAX_ENTRY_HEADER_CHARS) return false;
  return true;
}

/** Parse CV text into the section items coverage is measured against. */
export function parseCvItems(cvText: string): CvSourceItem[] {
  const headingToKind = new Map<string, CvItemKind>();
  for (const { kind, headings } of SECTION_KINDS) {
    for (const heading of headings) headingToKind.set(heading, kind);
  }

  const items: CvSourceItem[] = [];
  const seen = new Set<string>();
  let currentKind: CvItemKind | null = null;
  let header = '';
  let body: string[] = [];

  const pushItem = (kind: CvItemKind, label: string, detail: string): void => {
    const key = `${kind}:${normalizeHeading(detail)}`;
    if (!normalizeHeading(detail) || seen.has(key)) return;
    seen.add(key);
    items.push({ id: `${kind}-${items.length + 1}`, kind, label, detail });
  };

  const flush = (): void => {
    const detail = [header, ...body].join(' ').trim();
    const label = header;
    header = '';
    body = [];
    if (currentKind) pushItem(currentKind, toLabel(label), detail);
  };

  let previous: CvLine | undefined;
  for (const line of splitLines(cvText)) {
    const heading = normalizeHeading(line.text);
    const sectionKind = headingToKind.get(heading);
    if (sectionKind) {
      flush();
      currentKind = sectionKind;
      previous = undefined;
      continue;
    }
    if (EXIT_HEADINGS.has(heading)) {
      flush();
      currentKind = null;
      previous = undefined;
      continue;
    }
    if (!currentKind) continue;

    if (currentKind === 'skill') {
      for (const skill of splitSkillList(line.text)) {
        pushItem('skill', skill, skill);
      }
      previous = line;
      continue;
    }

    if (startsNewEntry(line, previous, !header)) {
      flush();
      header = line.text;
    } else {
      body.push(line.text);
    }
    previous = line;
  }
  flush();

  return items.slice(0, MAX_ITEMS);
}

/**
 * Content-bearing tokens of a piece of text.
 *
 * `keepGeneric` is used for the candidate's answers, where "model" and
 * "training" still matter for phrase context; CV items are matched on
 * distinctive tokens only.
 */
function tokenize(text: string, keepGeneric = false): string[] {
  const raw = text.toLowerCase().match(/[a-z][a-z0-9+#.]*/g) ?? [];
  const normalized = raw.map((token) =>
    token.endsWith('s') && SHORT_TECH_TERMS.has(token.slice(0, -1)) ? token.slice(0, -1) : token
  );
  return normalized.filter(
    (token) =>
      // Short technology names (Go, AI, ML) stay in even though ordinary words
      // that short would be noise.
      (token.length >= MIN_TOKEN_LENGTH || SHORT_TECH_TERMS.has(token)) &&
      !STOPWORDS.has(token) &&
      (keepGeneric || !GENERIC_TERMS.has(token)) &&
      (token.length > 4 || SHORT_TECH_TERMS.has(token) || /^[a-z]+[0-9]+$/.test(token))
  );
}

interface AnswerEvidence {
  questionId: string;
  question: string;
  text: string;
  tokens: Set<string>;
  bigrams: Set<string>;
  start: number | null;
  end: number | null;
}

function toBigrams(tokens: string[]): Set<string> {
  const bigrams = new Set<string>();
  for (let index = 0; index + 1 < tokens.length; index += 1) {
    bigrams.add(`${tokens[index]} ${tokens[index + 1]}`);
  }
  return bigrams;
}

function buildEvidence(pairs: TipsQAPair[]): AnswerEvidence[] {
  return pairs
    .map((pair) => {
      const answerText = pair.answer?.text?.trim() ?? '';
      // Only the candidate's own words count: an interviewer naming a project
      // does not mean the candidate discussed it.
      const tokens = tokenize(answerText, true);
      return {
        questionId: pair.question_id,
        question: pair.question_text,
        text: answerText,
        tokens: new Set(tokens),
        bigrams: toBigrams(tokens),
        start: typeof pair.answer?.start_time === 'number' ? pair.answer.start_time : null,
        end: typeof pair.answer?.end_time === 'number' ? pair.answer.end_time : null,
      };
    })
    .filter((evidence) => evidence.text.length > 0);
}

function weightOf(token: string): number {
  return Math.min(token.length, 12);
}

interface MatchResult {
  covered: boolean;
  /** True when the item has no distinctive vocabulary to judge it by. */
  generic: boolean;
  score: number;
  matchedTerms: string[];
  evidence: AnswerEvidence | null;
}

/** A long entry needs proportionally less of itself before it counts as discussed. */
const LONG_ENTRY_TOKENS = 8;

function scoreItem(
  itemTokens: string[],
  evidence: AnswerEvidence[],
  labelTokens: string[] = []
): MatchResult {
  const empty: MatchResult = {
    covered: false,
    generic: false,
    score: 0,
    matchedTerms: [],
    evidence: null,
  };
  if (itemTokens.length === 0 && labelTokens.length === 0) {
    // Nothing but shared field vocabulary: unjudgeable, and reported as such
    // rather than guessed at in either direction.
    return { ...empty, generic: true };
  }
  if (evidence.length === 0) {
    return empty;
  }

  const matchTokens = itemTokens.length > 0 ? itemTokens : labelTokens;
  const itemWeight = matchTokens.reduce((total, token) => total + weightOf(token), 0);
  const itemBigrams = toBigrams(itemTokens);
  const longEntry = itemTokens.length >= LONG_ENTRY_TOKENS;
  const labelBigrams = toBigrams(labelTokens);
  let best: MatchResult = { ...empty };

  for (const candidate of evidence) {
    const matched = itemTokens.filter((token) => candidate.tokens.has(token));
    const matchedWeight = matched.reduce((total, token) => total + weightOf(token), 0);
    const ratio = itemWeight === 0 ? 0 : matchedWeight / itemWeight;

    const phraseHits = [...itemBigrams].filter((bigram) => candidate.bigrams.has(bigram));
    const phraseRatio = itemBigrams.size === 0 ? 0 : phraseHits.length / itemBigrams.size;
    const labelMatched = labelTokens.filter((token) => candidate.tokens.has(token));
    const labelWeight = labelTokens.reduce((total, token) => total + weightOf(token), 0);
    const labelRatio =
      labelWeight === 0
        ? 0
        : labelMatched.reduce((total, token) => total + weightOf(token), 0) / labelWeight;
    const labelPhraseHits = [...labelBigrams].filter((bigram) => candidate.bigrams.has(bigram));
    const namedItemMentioned =
      (labelTokens.length === 1 &&
        labelMatched.length === 1 &&
        !SHORT_TECH_TERMS.has(labelMatched[0])) ||
      labelMatched.some((token) => DISTINCTIVE_CV_NAME_TERMS.has(token)) ||
      (labelMatched.length >= 2 && (labelRatio >= 0.5 || labelPhraseHits.length > 0));

    const score = Math.min(1, ratio * 0.75 + phraseRatio * 0.2);
    const labelScore = Math.min(1, labelRatio * 0.75 + (labelPhraseHits.length > 0 ? 0.2 : 0));

    let detailCovered: boolean;
    if (itemTokens.length === 1) {
      // A single distinctive term (a bare skill or tool) is discussed the moment
      // the candidate says it.
      detailCovered = ratio >= 0.99;
    } else if (longEntry) {
      // A CV entry with a dozen clauses needs a third of itself before it counts,
      // but never on one lucky keyword.
      detailCovered = ratio >= 0.3 && matched.length >= 2;
    } else {
      detailCovered =
        (ratio >= 0.5 && matched.length >= 2) ||
        (matched.some((token) => token.length >= 8) && ratio >= 0.35) ||
        phraseRatio >= 0.6;
    }

    const covered = detailCovered || namedItemMentioned;
    const bestScore = Math.max(score, labelScore);
    if ((covered && !best.covered) || (covered === best.covered && bestScore > best.score)) {
      best = {
        covered,
        generic: false,
        score: Number(bestScore.toFixed(3)),
        matchedTerms: [...new Set([...matched, ...labelMatched])],
        evidence: covered ? candidate : null,
      };
    }
  }

  return best;
}

function summarize(items: CvCoverageItem[]): CvCoverage['summary'] {
  const by_kind: CvCoverage['summary']['by_kind'] = {};
  for (const item of items) {
    const bucket = by_kind[item.kind] ?? { total: 0, discussed: 0 };
    bucket.total += 1;
    if (item.covered) bucket.discussed += 1;
    by_kind[item.kind] = bucket;
  }
  const judged = items.filter((item) => !item.generic);
  const discussed = judged.filter((item) => item.covered).length;
  return {
    total: judged.length,
    discussed,
    not_discussed: judged.length - discussed,
    not_judged: items.length - judged.length,
    by_kind,
  };
}

function excerpt(text: string): string {
  const normalized = text.replace(/\s+/g, ' ').trim();
  return normalized.length > EXCERPT_CHARS
    ? `${normalized.slice(0, EXCERPT_CHARS - 1)}…`
    : normalized;
}

/**
 * Match a parsed CV against the recorded Q&A pairs.
 *
 * A session with no CV text returns an explicit `available: false` result
 * rather than an empty success, so callers can say so instead of rendering a
 * meaningless 0% coverage.
 */
export function buildCvCoverage(
  sessionId: string,
  cvText: string | null | undefined,
  qaPairs: TipsQAPair[]
): CvCoverage {
  const trimmedCv = cvText?.trim() ?? '';
  if (!trimmedCv) {
    return {
      session_id: sessionId,
      available: false,
      reason: 'No CV text was stored for this session, so there is nothing to match.',
      coverage_ratio: 0,
      items: [],
      summary: { total: 0, discussed: 0, not_discussed: 0, not_judged: 0, by_kind: {} },
    };
  }

  const sourceItems = parseCvItems(trimmedCv);
  const evidence = buildEvidence(qaPairs);

  const items: CvCoverageItem[] = sourceItems.map((item) => {
    const itemTokens = [...new Set(tokenize(item.detail))];
    const labelTokens = [...new Set(tokenize(item.label))];
    const result = scoreItem(itemTokens, evidence, labelTokens);
    const match = result.evidence;
    return {
      ...item,
      covered: result.covered,
      generic: result.generic,
      score: result.score,
      matched_terms: result.matchedTerms,
      question_id: match?.questionId ?? null,
      question: match?.question ?? null,
      answer_start: match?.start ?? null,
      answer_end: match?.end ?? null,
      answer_excerpt: match ? excerpt(match.text) : null,
    };
  });

  const summary = summarize(items);
  return {
    session_id: sessionId,
    available: true,
    coverage_ratio:
      summary.total === 0 ? 0 : Number((summary.discussed / summary.total).toFixed(3)),
    items,
    summary,
  };
}

export type { CvCoverage, CvCoverageItem, CvItemKind, CvSourceItem };
