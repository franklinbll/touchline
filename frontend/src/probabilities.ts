export type Probabilities = [number, number, number]
export const clamp = (value: number, min = 0, max = 100) => Math.max(min, Math.min(max, Math.round(value)))
export function moveHandle(values: Probabilities, handle: number, position: number): Probabilities {
  const left = values[0], right = 100 - values[2]
  const next = clamp(position, handle === 0 ? 0 : left, handle === 0 ? right : 100)
  return handle === 0 ? [next, right - next, 100 - right] : [left, next - left, 100 - next]
}
export function setProbability(values: Probabilities, index: number, value: number): Probabilities {
  const next: Probabilities = [...values]
  next[index] = clamp(value)
  // Keep the next outcome where possible; the last absorbs the remaining percentage.
  const neighbor = (index + 1) % 3, remainder = (index + 2) % 3
  next[neighbor] = Math.min(next[neighbor], 100 - next[index])
  next[remainder] = 100 - next[index] - next[neighbor]
  return next
}
export function integerProbabilities(values: Probabilities): Probabilities {
  const home = clamp(values[0]), draw = clamp(values[1], 0, 100 - home)
  return [home, draw, 100 - home - draw]
}

// Mirrors ml/poisson_utils.py: every scoreline from 0–0 to 10–10, then scaled to total 1.
export function matchProbabilities(homeGoals: number, awayGoals: number): [number, number, number] {
  const goalChances = (average: number) => {
    const chances = [Math.exp(-average)]
    for (let goals = 1; goals <= 10; goals++) chances.push(chances[goals - 1] * average / goals)
    return chances
  }
  const home = goalChances(homeGoals), away = goalChances(awayGoals)
  let homeWin = 0, draw = 0, awayWin = 0
  home.forEach((homeChance, homeScore) => away.forEach((awayChance, awayScore) => {
    const scoreline = homeChance * awayChance
    if (homeScore > awayScore) homeWin += scoreline
    else if (homeScore === awayScore) draw += scoreline
    else awayWin += scoreline
  }))
  const total = homeWin + draw + awayWin
  return [homeWin / total, draw / total, awayWin / total]
}

// Mirrors backend/domain.py: squared errors summed over all three outcomes (0 is perfect, 2 is worst).
export function brierScore(percentages: Probabilities, actual: number): number {
  return percentages.reduce((sum, percentage, outcome) => sum + (percentage / 100 - (outcome === actual ? 1 : 0)) ** 2, 0)
}
