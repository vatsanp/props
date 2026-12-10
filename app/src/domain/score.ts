/**
 * Folding a sportsbook line into a card's score, on-device.
 *
 * The pipeline publishes the score from three components (softness, usage,
 * confidence). It cannot know the line: lines move every few minutes and
 * arrive through the Worker. So the line is applied here, the same way team
 * matchup edges are computed on-device in mismatch.ts -- because the input
 * changes faster than the pipeline runs.
 *
 * The line is judged by the bet it offers at the best book: our chance of the
 * over (how often he clears it, leaned toward the books' own number) priced at
 * that book's odds, as expected value -- see chance.ts.
 *
 *   x          = clamp(EV / ev_scale, -1, 1)
 *   adjustment = line_weight * x
 *   ceiling    = clamp(fair_ceiling + (1 - fair_ceiling) * EV / ev_scale, 0, 1)
 *   score      = min(clamp(pipeline score + adjustment, 0, 1), ceiling)
 *
 * The ceiling is what stops a great matchup from scoring 100 on a bet with no
 * edge: an average of 3.6 against a 3.5 line at -115 is close to a coin flip
 * at a losing price, so however soft the defense, it tops out near
 * fair_ceiling. Reaching 100 takes a strong matchup *and* EV of ev_scale.
 *
 * With no line the score is exactly the pipeline's, so cards with and without
 * lines stay on one scale.
 */

import type { PropsPayload, Recommendation } from '../api/schemas';
import { lineModel } from './chance';
import type { BookLine, Lines } from './odds';

export interface LiveScore {
  score: number;
  /** The pipeline's components, plus `value` (0..1, 0.5 = no edge) with a line. */
  components: Record<string, number>;
  /** The pipeline's weights for its three components. */
  weights: Record<string, number>;
  /** True when a line was available and folded in. */
  withLine: boolean;
  /** Expected value per unit staked at the best book. */
  ev: number | null;
  /** The book the EV is for. */
  book: BookLine | null;
  /** What the line added to (or took from) the pipeline score, before the cap. */
  adjustment: number;
  /** The most the line could have moved it. */
  lineWeight: number;
  /** The most this bet could score at its price. */
  ceiling: number;
  /** True when the ceiling, not the sum, set the score. */
  capped: boolean;
  /** The ceiling for a bet with no edge (line_model.fair_ceiling). */
  fairCeiling: number;
}

type Weights = Pick<PropsPayload, 'weights' | 'line_weight' | 'line_model'>;

const clamp = (x: number, low: number, high: number) => Math.min(high, Math.max(low, x));
const round4 = (x: number) => Math.round(x * 10000) / 10000;

export function liveScore(
  card: Recommendation,
  payload: Weights | undefined,
  lines: Lines | null,
): LiveScore {
  const lineWeight = payload?.line_weight ?? 0;
  const base: LiveScore = {
    score: card.score,
    components: card.components,
    weights: payload?.weights ?? {},
    withLine: false,
    ev: null,
    book: null,
    adjustment: 0,
    lineWeight,
    ceiling: 1,
    capped: false,
    fairCeiling: lineModel(payload).fair_ceiling,
  };
  const book = lines?.best ?? null;
  const ev = book?.ev ?? null;
  if (!(lineWeight > 0) || ev === null) return base;

  const model = lineModel(payload);
  const scale = model.ev_scale > 0 ? model.ev_scale : 0.1;
  const x = clamp(ev / scale, -1, 1);
  const adjustment = round4(lineWeight * x);
  const ceiling = round4(clamp(model.fair_ceiling + (1 - model.fair_ceiling) * (ev / scale), 0, 1));
  const sum = clamp(card.score + adjustment, 0, 1);
  return {
    ...base,
    score: round4(Math.min(sum, ceiling)),
    components: { ...card.components, value: round4(0.5 + x / 2) },
    withLine: true,
    ev,
    book,
    adjustment,
    ceiling,
    capped: ceiling < sum,
  };
}
