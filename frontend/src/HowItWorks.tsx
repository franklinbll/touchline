import { useState } from 'react'
import ProbabilitySelector from './ProbabilitySelector'
import { brierScore, matchProbabilities, type Probabilities } from './probabilities'

// The page uses one illustrative match throughout. Nothing here calls the backend.
const HOME = 'Man Utd', AWAY = 'Chelsea'
const outcomes = [`${HOME} win`, 'Draw', `${AWAY} win`]

const steps = [
  {title: 'Predict', text: [
    'Split 100% between a home win, a draw and an away win. Your official pick is the outcome you rate highest. If two are tied, you choose.',
    "Edit it as often as you like until the deadline (normally kickoff), as long as you haven't revealed the model.",
  ]},
  {title: 'Reveal', text: [
    "Once the model's prediction is ready, you can reveal it and compare it with yours.",
    'Revealing locks your prediction for good. Reveal before predicting, and you forfeit that match.',
  ]},
  {title: 'See how you did', text: [
    "When the result is in, Touchline scores your prediction and the model's against what actually happened.",
    'Picking the right outcome matters. So does how confident you were.',
  ]},
]

const featureGroups = [
  {icon: '▲', title: 'Recent form', text: "Points from each team's last five Premier League matches."},
  {icon: '⌂', title: 'Home and away form', text: "The home side's last five home games, and the away side's last five away games."},
  {icon: '⚽', title: 'Goals scored and conceded', text: 'How many goals each team scored and let in over its last five matches.'},
  {icon: '★', title: 'Team strength (Elo)', text: 'A long-running strength rating. Beating a strong side earns more than beating a weak one.'},
]

const faqs = [
  {question: "Why isn't a model prediction available for every match?", answer:
    "Usually the matchweek's predictions just haven't been published yet. Otherwise, a team is missing history: the model needs each side's last five Premier League matches, including five home games for the home team and five away games for the away team. A club new to the Premier League may not have them yet. Touchline never makes up missing numbers, so the model sits that match out. You can still make your own prediction."},
  {question: 'Where does Touchline get its data?', answer:
    'Fixtures and results come from the Football-Data.org API. Historical Premier League results going back to 2015–16 come from Football-Data.co.uk.'},
  {question: "Are the model's predictions guaranteed?", answer:
    "No. They're statistical estimates, not certainties, and they aren't betting advice."},
  {question: 'Can I change my prediction after revealing the model?', answer:
    "No. Revealing permanently locks your prediction. If you hadn't predicted yet, you forfeit that match."},
]

const brierPresets: {label: string; values: Probabilities}[] = [
  {label: `${AWAY} 55%`, values: [25, 20, 55]},
  {label: `${AWAY} 95%`, values: [3, 2, 95]},
]

function GoalEstimateDemo() {
  const [homeGoals, setHomeGoals] = useState(1.6), [awayGoals, setAwayGoals] = useState(1.3)
  const chances = matchProbabilities(homeGoals, awayGoals)
  const sliders = [
    {team: HOME, value: homeGoals, onChange: setHomeGoals},
    {team: AWAY, value: awayGoals, onChange: setAwayGoals},
  ]
  return <div className="panel demo">
    <h3>Try it: change the goal estimates</h3>
    <div className="goal-sliders">{sliders.map(s => <label key={s.team}>
      <span>{s.team} goal estimate <strong>{s.value.toFixed(1)}</strong></span>
      <input type="range" min={0.2} max={3.5} step={0.1} value={s.value} onChange={e => s.onChange(Number(e.target.value))}/>
    </label>)}</div>
    <div className="model-panel">
      <div className="prediction-probs model-probs" aria-live="polite">{chances.map((chance, i) =>
        <div key={outcomes[i]}><span>{outcomes[i]}</span><strong>{(chance * 100).toFixed(1)}%</strong></div>)}</div>
    </div>
    <p className="small muted">Illustrative example, not a live prediction. It uses the same calculation Touchline applies to real fixtures.</p>
  </div>
}

function BrierDemo() {
  const [values, setValues] = useState<Probabilities>(brierPresets[0].values)
  return <div className="panel demo">
    <h3>Try it: how would your prediction score?</h3>
    <p className="small muted">{HOME} (home) v {AWAY} (away). Choose a fan, or set your own percentages.</p>
    <div className="actions">{brierPresets.map(p =>
      <button key={p.label} type="button" className="secondary" onClick={() => setValues(p.values)}>{p.label}</button>)}</div>
    <ProbabilitySelector values={values} onChange={setValues}/>
    <div className="brier-results">{outcomes.map((outcome, i) =>
      <div key={outcome}><span>If it's a {i === 1 ? 'draw' : outcome}</span><strong>{brierScore(values, i).toFixed(3)}</strong></div>)}</div>
    <p className="small muted">Lower is better. For each outcome, Touchline squares the gap between your chance (as a decimal) and what happened (1 or 0), then adds the three together.</p>
  </div>
}

export default function HowItWorks({onStartPredicting}: {onStartPredicting: () => void}) {
  return <div className="how-it-works">
    <section className="how-hero">
      <p className="eyebrow">HOW IT WORKS</p>
      <h1>Football is unpredictable.<br/>That's the point.</h1>
      <p className="muted">Every fan has an opinion on the next match. Touchline asks how confident you really are, then puts your call up against a statistical model trained on historical Premier League results.</p>
      <p className="tagline">Your intuition. Our model. Your friends (coming soon).</p>
      <button onClick={onStartPredicting}>Start predicting</button>
      <div className="pitch"><span>YOUR INSTINCT</span><strong>vs.</strong><span>THE MODEL</span></div>
    </section>

    <section>
      <p className="eyebrow">MAKE YOUR CALL</p>
      <h2>Three steps. One challenge.</h2>
      <div className="info-grid steps">{steps.map((step, i) => <article key={step.title} className="panel">
        <span className="step-number">{i + 1}</span>
        <h3>{step.title}</h3>
        {step.text.map(line => <p key={line} className="muted">{line}</p>)}
      </article>)}</div>
    </section>

    <section>
      <p className="eyebrow">THE MODEL</p>
      <h2>Two models. One prediction.</h2>
      <p className="muted">One model estimates how many goals the home team might score. The other does the same for the away team. Touchline turns those two numbers into the chance of every possible scoreline, then adds them up into a home win, a draw and an away win.</p>
      <p className="muted">The goal estimates aren't score predictions. They describe how many goals each side would typically score in a match like this.</p>
      <GoalEstimateDemo/>
      <p className="notice"><strong>44% isn't a promise.</strong> With goal estimates of 1.6 and 1.3, {HOME} would be expected to win about 44 of 100 matches like this one, and not win the other 56. The most likely result doesn't always happen.</p>

      <h3 className="how-subheading">What the model looks at</h3>
      <div className="info-grid features">{featureGroups.map(group => <article key={group.title} className="panel">
        <span className="feature-icon" aria-hidden="true">{group.icon}</span>
        <h3>{group.title}</h3>
        <p className="muted">{group.text}</p>
      </article>)}</div>
      <p className="muted">That's 10 inputs in total, covering both teams. The model doesn't directly account for injuries, lineups, shots, expected goals (xG) or betting odds.</p>

      <h3 className="how-subheading">When predictions appear</h3>
      <p className="muted">Touchline usually publishes the model's predictions for a matchweek once the previous matchweek's scheduled matches have finished. Postponed and rearranged fixtures can follow different rules.</p>
      <p className="muted">Each prediction is made once, before kickoff, and never changes, even if a team plays again before the match. It reflects what was known when it was published.</p>

      <details className="panel details">
        <summary>Technical details</summary>
        <ul className="muted">
          <li>The two models are Poisson regression models, a standard way to estimate counts such as goals.</li>
          <li>They were trained once, offline, on the 2015–16 to 2023–24 seasons and checked against 2024–25. They aren't retrained each week: Touchline recalculates the inputs from completed results and gives them to the same models.</li>
          <li>Scorelines are calculated up to 10 goals per team, then the three outcomes are scaled to total exactly 100%.</li>
          <li>Five-match windows can include earlier Premier League seasons. Elo ratings start at 1500 when a club first appears in Touchline's Premier League data (2015–16 onwards) and carry over between seasons.</li>
          <li>Inputs: <code>HomeLast5Points</code>, <code>AwayLast5Points</code>, <code>HomeLast5HomePoints</code>, <code>AwayLast5AwayPoints</code>, <code>HomeLast5GoalsScored</code>, <code>AwayLast5GoalsScored</code>, <code>HomeLast5GoalsConceded</code>, <code>AwayLast5GoalsConceded</code>, <code>HomeElo</code>, <code>AwayElo</code>.</li>
        </ul>
      </details>
    </section>

    <section>
      <p className="eyebrow">SCORING</p>
      <h2>Who predicted better?</h2>
      <div className="info-grid scoring">
        <article className="panel"><h3>Correct or incorrect</h3><p className="muted">Your official pick is compared with the result. Pick the outcome that happens, and it's correct.</p></article>
        <article className="panel"><h3>Brier score</h3><p className="muted">How close your percentages were to what happened. 0 is perfect, 2 is the worst possible, and lower is better. Confidence pays off when you're right and costs you when you're wrong.</p></article>
      </div>
      <BrierDemo/>
      <p className="muted">Splitting it roughly 33 / 33 / 33 scores about 0.667 whatever happens. On your Performance page, you're compared with the model only on matches where you both made a prediction. One match proves little; a season tells you more.</p>
    </section>

    <section>
      <p className="eyebrow">FAQ</p>
      <h2>Questions</h2>
      <div className="faq">{faqs.map(faq => <details key={faq.question} className="details">
        <summary>{faq.question}</summary>
        <p className="muted">{faq.answer}</p>
      </details>)}</div>
    </section>

    <section className="panel coming-soon">
      <span className="badge">Coming soon</span>
      <h2>Challenge your friends</h2>
      <p className="muted">Private competitions where you can compare predictions with friends and follow a leaderboard all season.</p>
      <p className="muted">No money on the line. Just football knowledge and bragging rights.</p>
      <p className="small muted">Planned for a future update. Not available yet.</p>
    </section>

    <section className="how-cta">
      <h2>Trust your instincts. Challenge the numbers.</h2>
      <button onClick={onStartPredicting}>Start predicting</button>
    </section>
  </div>
}
