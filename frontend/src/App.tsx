import { useEffect, useState, type FormEvent } from 'react'
import type { Session } from '@supabase/supabase-js'
import { api, auth, initialize } from './client'
import ProbabilitySelector from './ProbabilitySelector'
import HowItWorks from './HowItWorks'
import { integerProbabilities, type Probabilities } from './probabilities'
import { getTeamCrest } from './data/teamCrests'

import { canEditPrediction, hasFinalResult, predictionStatus, statusLabels, outcomeLabels, type Pick } from './predictionStatus'
type Fixture = {home_team_id:number;away_team_id:number;match_id:number;home_team:string;away_team:string;kickoff_at:string;lock_at:string;revealed_at:string|null;status:string;state:string;matchweek:number;home:number|null;draw:number|null;away:number|null;official_pick:Pick|null;model_available:boolean;home_goals:number|null;away_goals:number|null;synced_at:string}
type Model = {home_win_probability:number;draw_probability:number;away_win_probability:number;home_expected_goals:number;away_expected_goals:number;generated_at:string}
type Board = {fixtures:Fixture[];current_matchweek:number|null;selected_matchweek:number|null;season:number}
type History = {matchweek:number;match_id:number;home_team:string;away_team:string;home_goals:number;away_goals:number;official_pick:Pick;user_correct:boolean;user_brier:number;model_correct:boolean|null;model_brier:number|null}
type Performance = {history:History[];summary:{completed_predictions:number;correct:number;average_brier:number|null;compared_matches:number;paired_user_correct:number;model_correct:number;paired_user_brier:number|null;model_brier:number|null}}
const number = (n:number|null|undefined) => n == null ? '—' : n.toFixed(3)
const message = (e:unknown) => e instanceof Error ? e.message : 'Something went wrong. Please retry.'
const short = (s:string) => s.replace(/ FC$| AFC$/g,'')

function Login(){
  const [signup,setSignup]=useState(false), [busy,setBusy]=useState(false), [notice,setNotice]=useState('')
  async function send(e:FormEvent<HTMLFormElement>){
    e.preventDefault();setBusy(true);setNotice('')
    const form=new FormData(e.currentTarget), email=String(form.get('email')),password=String(form.get('password'))
    try {
      const result=signup ? await auth.auth.signUp({email,password,options:{emailRedirectTo:window.location.origin}}) : await auth.auth.signInWithPassword({email,password})
      if(result.error) throw result.error
      if(signup && !result.data.session) setNotice('Check your email to confirm your account, then return here to sign in. If no email arrives, check spam or Supabase email settings.')
    } catch(e){setNotice(message(e))} finally{setBusy(false)}
  }
  return <main className="login"><section><p className="eyebrow">PREMIER LEAGUE · YOUR CALL</p><h1>The match starts<br/>with your prediction.</h1><p className="muted">Make your call. See what the model thinks. Track how you measure up across the season.</p><div className="pitch"><span>YOUR INSTINCT</span><strong>vs.</strong><span>THE MODEL</span></div></section><form className="panel auth" onSubmit={send}><h2>{signup?'Join the touchline':'Welcome back'}</h2><p className="muted">{signup?'Create your prediction account.':'Sign in to make your next call.'}</p><label>Email<input name="email" type="email" autoComplete="email" required/></label><label>Password<input name="password" type="password" minLength={8} autoComplete={signup?'new-password':'current-password'} required/></label><button disabled={busy}>{busy?'Please wait…':signup?'Create account':'Sign in'}</button>{notice&&<p role="status" className="notice">{notice}</p>}<button type="button" className="text-button" onClick={()=>{setSignup(!signup);setNotice('')}}>{signup?'Already have an account? Sign in':'New here? Create an account'}</button></form></main>
}

function Crest({id,name}:{id:number;name:string}) {
  const [failed,setFailed]=useState(false), src=getTeamCrest(id)
  return src&&!failed?<img className="crest" src={src} alt="" onError={()=>setFailed(true)}/>:<span className="crest crest-fallback" aria-label={name+' crest unavailable'}>{name.split(' ').map(w=>w[0]).slice(0,3).join('')}</span>
}

function MatchCard({fixture:f,refresh}:{fixture:Fixture;refresh:()=>Promise<void>}){
  const [editing,setEditing]=useState(false),[busy,setBusy]=useState(false),[error,setError]=useState(''),[model,setModel]=useState<Model|null>(null),[confirm,setConfirm]=useState(false)
  const [values,setValues]=useState<Probabilities>([34,33,33]),[pick,setPick]=useState<Pick|''>('')
  const [localReveal,setLocalReveal]=useState<string|null>(null), [modelError,setModelError]=useState(''), [retryModel,setRetryModel]=useState(0)
  const [,updateDeadline]=useState(0)
  const finished=hasFinalResult(f)
  const current={...f,revealed_at:f.revealed_at??(finished?null:localReveal)}
  const editable=canEditPrediction(current)
  const modelAllowed=finished||!!current.revealed_at
  const shownModel=modelAllowed?model:null
  const modelValues=shownModel?[shownModel.home_win_probability,shownModel.draw_probability,shownModel.away_win_probability]:[]
  const outcomes:Pick[]=['H','D','A'], highest=Math.max(...values), winners=outcomes.filter((_,i)=>values[i]===highest)
  const badgeState=predictionStatus(current)
  // Match the deterministic H/D/A tie order used in performance scoring.
  const modelPick=outcomes[modelValues.indexOf(Math.max(...modelValues))]
  const official=winners.length===1?winners[0]:winners.includes(pick as Pick)?pick:''
  useEffect(()=>{
    const delay=Date.parse(f.lock_at)-Date.now()
    if(delay<0||delay>2147483000)return
    const timer=window.setTimeout(()=>updateDeadline(n=>n+1),delay+1)
    return()=>clearTimeout(timer)
  },[f.lock_at])
  useEffect(()=>{
    let active=true
    setModelError('')
    if(!modelAllowed){setModel(null);return}
    if(f.model_available) api<Model>(`/fixtures/${f.match_id}/model`)
      .then(m=>{if(active)setModel(m)})
      .catch(e=>{if(active)setModelError(message(e))})
    return()=>{active=false}
  },[f.match_id,modelAllowed,f.model_available,retryModel])
  function edit(){setValues(integerProbabilities([f.home??34,f.draw??33,f.away??33]));setPick(f.official_pick??'');setError('');setEditing(true)}
  async function save(e:FormEvent){e.preventDefault();if(!canEditPrediction(current)||!official)return;setBusy(true);setError('');try{await api(`/fixtures/${f.match_id}/prediction`,'PUT',{home:values[0],draw:values[1],away:values[2],official_pick:official});setEditing(false);await refresh()}catch(e){setError(message(e))}finally{setBusy(false)}}
  async function reveal(){setBusy(true);setError('');try{setModel(await api<Model>(`/fixtures/${f.match_id}/reveal`,'POST'));if(!finished)setLocalReveal(new Date().toISOString());setConfirm(false);setEditing(false);await refresh()}catch(e){setError(message(e))}finally{setBusy(false)}}
  return <article className={'match panel status-'+badgeState+(editing&&editable?' expanded':'')}><div className="match-top"><time dateTime={f.kickoff_at}>{new Date(f.kickoff_at).toLocaleTimeString([],{hour:'2-digit',minute:'2-digit'})} · {f.status.toLowerCase().replaceAll('_',' ')}</time><span className={'badge '+badgeState}>{statusLabels[badgeState]}</span></div>
    <div className="teams"><div className="team"><Crest id={f.home_team_id} name={f.home_team}/><strong>{short(f.home_team)}</strong></div><span>{f.home_goals!=null&&f.away_goals!=null?`${f.home_goals} : ${f.away_goals}`:'vs'}</span><div className="team away-team"><strong>{short(f.away_team)}</strong><Crest id={f.away_team_id} name={f.away_team}/></div></div>
    {f.official_pick&&<section className="your-call" aria-label="Your prediction">
      <h3>YOUR CALL · {outcomeLabels[f.official_pick].toUpperCase()}</h3>
      <div className="prediction-probs">{[f.home,f.draw,f.away].map((v,i)=><div key={i}><span>{['Home','Draw','Away'][i]}</span><strong>{v}%</strong></div>)}</div>
    </section>}
    {badgeState==='forfeited'&&<p className="forfeit-note">Prediction opportunity forfeited. You revealed the model before submitting your prediction.</p>}
    {editing&&editable&&<form onSubmit={save} className="prediction-form"><h2>Make your prediction</h2><p className="muted small">Adjust the bar or enter your percentages below.</p><fieldset disabled={busy}><ProbabilitySelector values={values} onChange={v=>{setValues(v);setPick('')}}/>
      <label>Predicted winner {winners.length>1?'(choose a tied outcome)':''}<select required value={official} onChange={e=>setPick(e.target.value as Pick)}><option value="" disabled>Choose an outcome</option>{winners.map(w=><option value={w} key={w}>{w==='H'?short(f.home_team)+' (Home)':w==='D'?'Draw':short(f.away_team)+' (Away)'}</option>)}</select></label>
      <div className="actions"><button disabled={busy||!official}>✓ Save prediction</button><button type="button" className="secondary" onClick={()=>setEditing(false)}>Cancel</button></div></fieldset></form>}
    {modelAllowed&&<section className="model" aria-label="Model prediction">
      {shownModel?<><div className="model-panel"><h3>MODEL · {outcomeLabels[modelPick]?.toUpperCase()}</h3>
        <div className="prediction-probs model-probs">{modelValues.map((v,i)=><div key={i}><span>{['Home','Draw','Away'][i]}</span><strong>{(v*100).toFixed(1)}%</strong></div>)}</div>
      </div><p className="small muted">Expected goals: {shownModel.home_expected_goals.toFixed(2)} – {shownModel.away_expected_goals.toFixed(2)} · Generated {new Date(shownModel.generated_at).toLocaleString()}</p></>
      :!f.model_available?<p className="small muted">No stored model prediction is available for this fixture.</p>
      :modelError?<p className="error" role="alert">{modelError} <button className="secondary" onClick={()=>setRetryModel(n=>n+1)}>Retry model</button></p>
      :<p className="small muted" role="status">Loading stored model prediction…</p>}
    </section>}
    {confirm&&!modelAllowed&&<div className="notice"><p>{f.official_pick?'Revealing permanently locks your saved prediction.':editable?'Viewing the model first permanently forfeits your prediction for this match.':'Submissions have closed. Viewing the model cannot create a prediction.'}</p><div className="actions"><button disabled={busy} onClick={reveal}>Confirm reveal</button><button disabled={busy} className="secondary" onClick={()=>setConfirm(false)}>Cancel</button></div></div>}
    {!modelAllowed&&!confirm&&!(editing&&editable)&&<div className="actions">{editable&&<button disabled={busy} onClick={edit}>{f.official_pick?'Edit prediction':'Make my prediction'}</button>}<button className="secondary" disabled={busy||!f.model_available} onClick={()=>setConfirm(true)}>{f.model_available?'Reveal model prediction':'Model not available yet'}</button></div>}
    {!editable&&f.official_pick&&<p className="small muted lock-note">Prediction permanently locked.</p>}
    {badgeState==='expired'&&<p className="small muted lock-note">Prediction deadline passed or submissions closed. No prediction submitted.</p>}{error&&<p role="alert" className="error">{error}</p>}
  </article>
}

type Profile = {user_id:string;display_name:string|null}
function ProfileEditor({profile,onSaved}:{profile:Profile|null;onSaved:(p:Profile)=>void}){
  const [name,setName]=useState(profile?.display_name??''),[busy,setBusy]=useState(false),[notice,setNotice]=useState('')
  useEffect(()=>{setName(profile?.display_name??'')},[profile])
  async function save(e:FormEvent){e.preventDefault();setBusy(true);setNotice('');try{onSaved(await api<Profile>('/profile','PUT',{display_name:name}));setNotice('Display name saved.')}catch(e){setNotice(message(e))}finally{setBusy(false)}}
  return <form className="profile-form" onSubmit={save}><label>Display name<input value={name} maxLength={50} onChange={e=>setName(e.target.value)} autoComplete="nickname" disabled={!profile||busy}/></label><p className="small muted">Optional · up to 50 characters. Leave blank to use your account fallback.</p><button disabled={!profile||busy}>{busy?'Saving…':'Save display name'}</button>{notice&&<p role="status">{notice}</p>}</form>
}

function Stats({data}:{data:Performance|null}){return <div className="stats"><div><span>Completed predictions</span><strong>{data?.summary.completed_predictions??'—'}</strong></div><div><span>Correct calls</span><strong>{data?.summary.correct??'—'}</strong></div><div><span>Your average Brier</span><strong>{number(data?.summary.average_brier)}</strong></div></div>}

function Dashboard({session}:{session:Session}){
  const [tab,setTab]=useState('Home'),[board,setBoard]=useState<Board|null>(null),[performance,setPerformance]=useState<Performance|null>(null),[week,setWeek]=useState(''),[error,setError]=useState(''),[loading,setLoading]=useState(false)
  async function refresh(){setLoading(true);setError('');try{const [b,p]=await Promise.all([api<Board>('/fixtures'+(week?'?matchweek='+week:'')),api<Performance>('/performance')]);setBoard(b);setPerformance(p)}catch(e){setError(message(e))}finally{setLoading(false)}}
  useEffect(()=>{void refresh()},[week])
  useEffect(()=>{const timer=window.setInterval(()=>{void refresh()},60000);return()=>clearInterval(timer)},[week])
  const [profile,setProfile]=useState<Profile|null>(null),[profileError,setProfileError]=useState('')
  async function loadProfile(){setProfileError('');try{setProfile(await api<Profile>('/profile'))}catch(e){setProfileError(message(e))}}
  useEffect(()=>{void loadProfile()},[])
  const displayName=profile?.display_name||session.user.email?.split('@')[0]||'Player'
  const groups:Record<string,Fixture[]>={}
  for(const f of board?.fixtures??[]){const day=new Date(f.kickoff_at).toLocaleDateString([],{weekday:'long',month:'long',day:'numeric'});(groups[day]??=[]).push(f)}
  return <><aside className="sidebar"><a className="sidebar-brand" href="/"><span aria-hidden="true">⚽</span><div>Touchline<small>Premier League Predictor</small></div></a><nav aria-label="Main navigation">{['Home','Performance','Competitions','How It Works','Profile'].map(t=><button key={t} aria-current={tab===t?'page':undefined} className={tab===t?'selected':''} onClick={()=>setTab(t)}><span aria-hidden="true">{({Home:"⌂",Performance:"▥",Competitions:"♜","How It Works":"?",Profile:"○"} as Record<string,string>)[t]}</span>{t}</button>)}</nav><div className="league-label"><strong>Premier League</strong><span>{board?.season??"—"} – {board?board.season+1:"—"} Season</span></div></aside><div className="account-bar"><button className="account-button" onClick={()=>setTab("Profile")}><span className="avatar">{Array.from(displayName).slice(0,2).join("").toUpperCase()}</span>{displayName}<span aria-hidden="true">⌄</span></button></div><main className="dashboard">{error&&<div className="error" role="alert">{error} <button className="secondary" onClick={()=>void refresh()}>Retry</button></div>}
    {tab==='Home'&&<><div className="page-title"><div><h1>Matchweek {board?.selected_matchweek??'—'}</h1><p className="muted">Premier League · Times shown in your timezone</p></div><div className="week-controls"><button className="secondary" aria-label="Previous matchweek" disabled={!board?.selected_matchweek||board.selected_matchweek<=1||loading} onClick={()=>setWeek(String((board?.selected_matchweek??1)-1))}>‹</button><label><span className="sr-only">Matchweek</span><select value={week} onChange={e=>setWeek(e.target.value)}><option value="">Current {board?.current_matchweek?`· ${board.current_matchweek}`:''}</option>{Array.from({length:38},(_,i)=><option key={i} value={i+1}>Matchweek {i+1}</option>)}</select></label><button className="secondary" aria-label="Next matchweek" disabled={!board?.selected_matchweek||board.selected_matchweek>=38||loading} onClick={()=>setWeek(String((board?.selected_matchweek??1)+1))}>›</button></div></div>{loading&&!board&&<p role="status">Loading fixtures…</p>}{board&&!board.fixtures.length&&<div className="panel empty">No fixtures available for this matchweek.</div>}{Object.entries(groups).map(([date,fixtures])=><section key={date}><h3 className="date-heading">{date}</h3><div className="match-grid">{fixtures.map(f=><MatchCard key={f.match_id} fixture={f} refresh={refresh}/>)}</div></section>)}<p className="small muted">Predictions close at kickoff or an earlier locked deadline after rescheduling. Models are published after the previous matchweek finishes, subject to complete team history. Deferred fixtures and exceptional delays use a catch-up window.</p></>}
    {tab==='Performance'&&<><p className="eyebrow">THE SEASON SO FAR</p><h1>Every call counts.</h1><Stats data={performance}/><section className="panel"><h2>You vs. the model</h2><p className="muted">Compared on the same {performance?.summary.compared_matches??0} completed matches you predicted. Forfeits are excluded. Lower Brier is better.</p><div className="comparison"><div><span>You</span><strong>{number(performance?.summary.paired_user_brier)}</strong><small>{performance?.summary.paired_user_correct??0} correct</small></div><div><span>Model</span><strong>{number(performance?.summary.model_brier)}</strong><small>{performance?.summary.model_correct??0} correct</small></div></div></section><h2>Match history</h2>{!performance?.history.length?<div className="panel empty">Your completed predictions will appear here after results are synchronized.</div>:<div className="table-wrap"><table><thead><tr><th scope="col">MW</th><th>Match</th><th>Result</th><th>Your pick</th><th>Your Brier</th><th>Model Brier</th></tr></thead><tbody>{performance.history.map(h=><tr key={h.match_id}><td>{h.matchweek}</td><td>{short(h.home_team)} – {short(h.away_team)}</td><td>{h.home_goals}–{h.away_goals}</td><td>{h.official_pick} · {h.user_correct?'Correct':'Incorrect'}</td><td>{number(h.user_brier)}</td><td>{number(h.model_brier)}</td></tr>)}</tbody></table></div>}</>}
    {tab==='Competitions'&&<><p className="eyebrow">PLAY TOGETHER</p><h1>Friend competitions.</h1><div className="panel empty"><h2>Not available in this MVP</h2><p className="muted">Your individual predictions and performance are fully separate from competitions. Join codes, membership locks, matchweek eligibility and standings have not been implemented yet.</p></div></>}
    {tab==='How It Works'&&<HowItWorks onStartPredicting={()=>{setTab('Home');window.scrollTo(0,0)}}/>}
    {tab==='Profile'&&<><p className="eyebrow">YOUR ACCOUNT</p><h1>On the touchline.</h1><div className="panel"><h2>{displayName}</h2><p className="account-email">{session.user.email}</p>{profileError&&<p className="error" role="alert">{profileError} <button className="secondary" onClick={()=>void loadProfile()}>Retry profile</button></p>}<ProfileEditor profile={profile} onSaved={setProfile}/><p className="muted">Signed in securely with Supabase Auth.</p><button className="secondary" onClick={async()=>{const {error}=await auth.auth.signOut();if(error)setError(error.message)}}>Sign out</button></div><Stats data={performance}/></>}
  </main></>
}

let boot:ReturnType<typeof initialize>|undefined
export default function App(){
  const [session,setSession]=useState<Session|null>(null),[ready,setReady]=useState(false),[error,setError]=useState('')
  useEffect(()=>{let active=true;let unsubscribe:(()=>void)|undefined;boot??=initialize();boot.then(async client=>{const {data}=await client.auth.getSession();if(!active)return;setSession(data.session);setReady(true);unsubscribe=client.auth.onAuthStateChange((_event,next)=>setSession(next)).data.subscription.unsubscribe}).catch(e=>{if(active)setError(message(e))});return()=>{active=false;unsubscribe?.()}},[])
  return <div className={session?"app signed-in":"app"}><header className="public-header"><a href="/" className="brand"><span className="brand-icon">T</span>touchline<span className="brand-tag">PREMIER LEAGUE PREDICTOR</span></a><span className="live-label"><i/>{session?'Your season, in play':'Make your call'}</span></header>{error?<main className="panel setup"><h1>Finish connecting the app</h1><p role="alert">{error}</p><p>Add SUPABASE_URL and a public SUPABASE_PUBLISHABLE_KEY to the backend .env, then refresh.</p><button onClick={()=>window.location.reload()}>Try again</button></main>:!ready?<main className="empty" role="status">Connecting…</main>:session?<Dashboard key={session.user.id} session={session}/>:<Login/>}<footer><div className="footer-sources"><a href="https://www.football-data.org/" target="_blank" rel="noreferrer">Football data provided by the Football-Data.org API ↗</a><a href="https://www.football-data.co.uk/" target="_blank" rel="noreferrer">Historical results from Football-Data.co.uk ↗</a></div><span>Club names and crests are trademarks of their respective owners, shown for identification only. Touchline is a personal, non-commercial project and isn't affiliated with the Premier League or any club.</span></footer></div>
}
