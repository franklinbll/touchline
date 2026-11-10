import assert from 'node:assert/strict'
import ts from 'typescript'
import { readFile } from 'node:fs/promises'
const source=await readFile(new URL('./src/predictionStatus.ts',import.meta.url),'utf8')
const js=ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.ESNext}}).outputText
const {predictionStatus,canEditPrediction,hasFinalResult}=await import('data:text/javascript;base64,'+Buffer.from(js).toString('base64'))
const now=Date.parse('2026-11-10T12:00:00Z')
const fixture={state:'open',status:'TIMED',lock_at:'2026-11-10T13:00:00Z',revealed_at:null,official_pick:null,home_goals:null,away_goals:null}
let checks=0
function check(changes,expected,time=now){assert.equal(predictionStatus({...fixture,...changes},time),expected);checks++}
check({},'not-predicted')
check({state:'predicted',official_pick:'H'},'predicted')
check({state:'predicted',official_pick:'H'},'locked',Date.parse(fixture.lock_at))
check({},'expired',Date.parse(fixture.lock_at))
check({state:'revealed',official_pick:'H',revealed_at:'2026-11-10T11:00:00Z'},'locked')
check({state:'forfeited',revealed_at:'2026-11-10T11:00:00Z'},'forfeited')
for(const status of ['FINISHED','IN_PLAY','PAUSED','POSTPONED','SUSPENDED','CANCELLED','AWARDED']){
 check({status,state:'locked',official_pick:'D'},'locked')
 assert.equal(canEditPrediction({...fixture,status}),false)
}
for(const result of [{home_goals:2,away_goals:1,pick:'H'},{home_goals:1,away_goals:1,pick:'D'},{home_goals:0,away_goals:1,pick:'A'}]){
 const final={status:'FINISHED',state:'locked',home_goals:result.home_goals,away_goals:result.away_goals}
 check({...final,official_pick:result.pick},'correct')
 check({...final,official_pick:result.pick==='H'?'A':'H'},'incorrect')
 check({...final,official_pick:null},'expired')
 check({...final,state:'forfeited',revealed_at:'2026-11-10T11:00:00Z'},'forfeited')
 // A legacy reveal at/after the deadline does not turn an expired opportunity into a forfeit.
 check({...final,state:'forfeited',revealed_at:fixture.lock_at},'expired')
 check({...final,state:'forfeited',revealed_at:'2026-11-10T15:00:00Z'},'expired')
}
// The stored tied pick wins even when Home is the first maximum.
check({status:'FINISHED',state:'locked',home_goals:1,away_goals:1,official_pick:'D',home:50,draw:50,away:0},'correct')
check({status:'FINISHED',state:'locked',home_goals:2,away_goals:1,official_pick:'D',home:50,draw:50,away:0},'incorrect')
assert.equal(hasFinalResult({...fixture,status:'FINISHED',home_goals:0,away_goals:0}),true)
assert.equal(hasFinalResult({...fixture,status:'FINISHED',home_goals:0}),false)
assert.equal(hasFinalResult({...fixture,status:'IN_PLAY',home_goals:0,away_goals:0}),false)
console.log(`${checks} status cases passed, plus final-result and editability checks`)
