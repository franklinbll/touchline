import assert from 'node:assert/strict'
import ts from 'typescript'
import { readFile } from 'node:fs/promises'
const source = await readFile(new URL('./src/probabilities.ts',import.meta.url),'utf8')
const compiled = ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.ESNext}}).outputText
const {moveHandle,setProbability,integerProbabilities,matchProbabilities,brierScore} = await import('data:text/javascript;base64,'+Buffer.from(compiled).toString('base64'))
let checks=0
function valid(v){assert.equal(v.reduce((a,b)=>a+b),100);assert.ok(v.every(n=>Number.isInteger(n)&&n>=0&&n<=100));checks++}
for(const v of [[100,0,0],[0,100,0],[0,0,100],[50,25,25],[33,34,33],[50,0,50],[0,50,50]]){
  assert.deepEqual(integerProbabilities(v),v)
  for(let position=-10;position<=110;position++){
    for(let handle=0;handle<2;handle++)valid(moveHandle(v,handle,position))
    for(let index=0;index<3;index++)valid(setProbability(v,index,position))
  }
}
assert.deepEqual(moveHandle([50,25,25],0,100),[75,0,25])
assert.deepEqual(moveHandle([50,25,25],1,0),[50,0,50])
assert.deepEqual(setProbability([50,25,25],0,60),[60,25,15])
assert.deepEqual(setProbability([50,25,25],1,90),[0,90,10])
valid(integerProbabilities([33.33,33.34,33.33]))
// How It Works demos: expected values come from ml/poisson_utils.py and backend/domain.py.
const close=(actual,expected)=>{assert.ok(Math.abs(actual-expected)<1e-12,`${actual} != ${expected}`);checks++}
for(const [home,away,expected] of [
  [1.6,1.3,[0.4443976468353032,0.24468483459965543,0.3109175185650413]],
  [0.2,3.5,[0.007558716719706129,0.04535101784854347,0.9470902654317503]],
  [1.0,1.0,[0.34574583562334493,0.30850832875331013,0.34574583562334493]],
]) matchProbabilities(home,away).forEach((p,i)=>close(p,expected[i]))
for(const [values,expected] of [
  [[25,20,55],[0.905,1.005,0.305]],
  [[3,2,95],[1.8438,1.8638,0.0038]],
  [[100,0,0],[0,2,2]],
]) expected.forEach((score,outcome)=>close(brierScore(values,outcome),score))
console.log(`${checks} probability invariant checks passed`)
