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
