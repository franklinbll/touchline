export type Pick = 'H' | 'D' | 'A'
export type PredictionStatus = 'not-predicted' | 'predicted' | 'locked' | 'correct' | 'incorrect' | 'forfeited' | 'expired'
type StatusFixture = {
  status: string; state: string; lock_at: string; revealed_at: string | null
  official_pick: Pick | null; home_goals: number | null; away_goals: number | null
}
export const statusLabels: Record<PredictionStatus,string> = {
  'not-predicted': 'Not Predicted', predicted: 'Predicted', locked: 'Locked',
  correct: 'Correct', incorrect: 'Incorrect', forfeited: 'Forfeited', expired: 'Expired',
}
export const outcomeLabels: Record<Pick,string> = {H:'Home', D:'Draw', A:'Away'}
export function hasFinalResult(f: StatusFixture): boolean {
  return f.status === 'FINISHED' && f.home_goals != null && f.away_goals != null
}
export function canEditPrediction(f: StatusFixture, now = Date.now()): boolean {
  return ['open','predicted'].includes(f.state) && !f.revealed_at
    && ['TIMED','SCHEDULED'].includes(f.status) && now < Date.parse(f.lock_at)
}
export function predictionStatus(f: StatusFixture, now = Date.now()): PredictionStatus {
  if (f.official_pick) {
    if (hasFinalResult(f)) {
      const actual: Pick = f.home_goals! > f.away_goals! ? 'H' : f.home_goals! < f.away_goals! ? 'A' : 'D'
      // The stored pick resolves ties; probabilities must never substitute for it.
      return f.official_pick === actual ? 'correct' : 'incorrect'
    }
    return canEditPrediction(f,now) ? 'predicted' : 'locked'
  }
  // Older clients could reveal after the deadline. That is not a lost opportunity.
  if (f.revealed_at && Date.parse(f.revealed_at) < Date.parse(f.lock_at)) return 'forfeited'
  return canEditPrediction(f,now) ? 'not-predicted' : 'expired'
}
