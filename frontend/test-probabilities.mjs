import assert from 'node:assert/strict'
import ts from 'typescript'
import { readFile } from 'node:fs/promises'
const source = await readFile(new URL('./src/probabilities.ts',import.meta.url),'utf8')
const compiled = ts.transpileModule(source,{compilerOptions:{module:ts.ModuleKind.ESNext}}).outputText
const {moveHandle,setProbability,integerProbabilities} = await import('data:text/javascript;base64,'+Buffer.from(compiled).toString('base64'))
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
console.log(`${checks} probability invariant checks passed`)
