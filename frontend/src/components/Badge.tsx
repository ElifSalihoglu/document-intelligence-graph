import type { Decision } from '../api/extractions'
import {
  DECISION_LABELS,
  DECISION_TONES,
  RUN_LABELS,
  RUN_TONES,
  type RunView,
  type Tone,
} from '../lib/outcome'

const TONES: Record<Tone, string> = {
  neutral: 'border-rule bg-paper-deep text-muted',
  forest: 'border-forest/40 bg-forest-tint text-forest-deep',
  clay: 'border-clay/40 bg-clay-tint text-clay',
  cobalt: 'border-cobalt/40 bg-cobalt-tint text-cobalt',
  mustard: 'border-mustard/60 bg-mustard-tint text-mustard-deep',
}

const GLYPHS: Record<Tone, string> = {
  neutral: '○',
  forest: '✓',
  clay: '✕',
  cobalt: '…',
  mustard: '!',
}

export function Badge({ tone, children }: { tone: Tone; children: string }) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-sm border px-1.5 py-0.5 text-xs font-medium whitespace-nowrap ${TONES[tone]}`}
    >
      <span aria-hidden="true">{GLYPHS[tone]}</span>
      {children}
    </span>
  )
}

/** The state of the extraction run. Says nothing about whether the data can be trusted. */
export function RunBadge({ view }: { view: RunView }) {
  return <Badge tone={RUN_TONES[view]}>{RUN_LABELS[view]}</Badge>
}

/** The guardrail verdict on what was extracted. Independent of whether the run finished. */
export function DecisionBadge({ decision }: { decision: Decision }) {
  return <Badge tone={DECISION_TONES[decision]}>{DECISION_LABELS[decision]}</Badge>
}
