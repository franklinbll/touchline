// Optional browser smoke test: npm install --no-save --package-lock=false playwright
// Uses Edge and in-memory API responses; never connects to a live backend or Auth server.
import { chromium } from 'playwright'
import { createServer } from 'vite'
import assert from 'node:assert/strict'
import { readFile } from 'node:fs/promises'
const server=await createServer({root:new URL('.',import.meta.url).pathname.replace(/^\/([A-Za-z]:)/,'$1'),server:{port:5179,host:'127.0.0.1'},configFile:false})
await server.listen()
let browser
try {
 browser=await chromium.launch({channel:'msedge',headless:true})
 const page=await browser.newPage({viewport:{width:1600,height:1000}})
 const baselineCss=process.env.TOUCHLINE_BASELINE_CSS ? await readFile(process.env.TOUCHLINE_BASELINE_CSS,'utf8') : null
 async function checkStyles(label,target=page){
  if(!baselineCss)return
  const differences=await target.evaluate(async baseline=>{
   const style=document.querySelector('style[data-vite-dev-id$="/src/style.css"]')
   if(!style)throw Error('App stylesheet not found')
   const current=style.textContent
   const snapshot=()=>Array.from(document.querySelectorAll('body *')).flatMap((el,index)=>['','::before','::after'].map(pseudo=>{
    const css=getComputedStyle(el,pseudo||null)
    return {element:index+':'+el.tagName+'.'+el.className+pseudo,values:Object.fromEntries(Array.from(css).map(key=>[key,css.getPropertyValue(key)]))}
   }))
   const after=snapshot()
   style.textContent=baseline
   const before=snapshot()
   style.textContent=current
   return after.flatMap((entry,i)=>Object.keys(entry.values).filter(key=>entry.values[key]!==before[i].values[key]).map(key=>({element:entry.element,key,before:before[i].values[key],after:entry.values[key]})))
  },baselineCss)
  assert.deepEqual(differences,[],label+' computed styles changed')
 }
 const errors=[];page.on('pageerror',e=>errors.push(e.message))
 const uid='00000000-0000-0000-0000-000000000001'
 const future=new Date(Date.now()+86400000).toISOString()
 const fixtures=[
 {match_id:1,home_team_id:65,away_team_id:63,home_team:'Manchester City FC',away_team:'Fulham FC'},
 {match_id:2,home_team_id:1044,away_team_id:351,home_team:'AFC Bournemouth',away_team:'Nottingham Forest FC'},
 {match_id:3,home_team_id:58,away_team_id:71,home_team:'Aston Villa FC',away_team:'Sunderland AFC'},
 {match_id:4,home_team_id:9999,away_team_id:61,home_team:'Unknown Club',away_team:'Chelsea FC'}
 ].map(f=>({...f,kickoff_at:future,lock_at:future,status:'TIMED',state:'open',revealed_at:null,matchweek:12,home:null,draw:null,away:null,official_pick:null,model_available:true,home_goals:null,away_goals:null}))
 const past=new Date(Date.now()-86400000).toISOString(), early=new Date(Date.now()-172800000).toISOString()
 const completed={...fixtures[0],kickoff_at:past,lock_at:past,status:'FINISHED',state:'locked',home_goals:1,away_goals:1,home:50,draw:50,away:0,official_pick:'D'}
 fixtures.push(
  {...completed,match_id:5},
  {...completed,match_id:6,official_pick:'H'},
  {...completed,match_id:7,state:'missed',official_pick:null,home:null,draw:null,away:null},
  {...completed,match_id:8,state:'forfeited',official_pick:null,home:null,draw:null,away:null,revealed_at:early},
  {...completed,match_id:9,model_available:false},
  {...completed,match_id:10,status:'IN_PLAY'},
  {...completed,match_id:11,away_goals:null}
 )
 const model={home_win_probability:.5,draw_probability:.3,away_win_probability:.2,home_expected_goals:1.5,away_expected_goals:1,generated_at:new Date().toISOString()}
 let profile={user_id:uid,display_name:null},modelReads=[]
 await page.addInitScript(({uid})=>localStorage.setItem('sb-touchline-test-auth-token',JSON.stringify({access_token:'test-token',refresh_token:'test-refresh',expires_at:4102444800,expires_in:99999999,token_type:'bearer',user:{id:uid,email:'player@example.invalid',aud:'authenticated',role:'authenticated'}})),{uid})
 await page.route('**/*',async route=>{
  const url=new URL(route.request().url())
  if(url.hostname!=='127.0.0.1')return route.abort()
  if(!url.pathname.startsWith('/api/'))return route.continue()
  let data={}
  const path=url.pathname,method=route.request().method()
  if(path==='/api/config')data={supabase_url:'https://touchline-test.supabase.co',supabase_key:'sb_publishable_test'}
  else if(path==='/api/fixtures')data={fixtures,current_matchweek:12,selected_matchweek:12,season:2026}
  else if(path==='/api/performance')data={history:[{match_id:5,matchweek:7,home_team:'Manchester City',away_team:'Fulham',home_goals:1,away_goals:1,official_pick:'D',user_correct:true,user_brier:.5,model_brier:.78}],summary:{completed_predictions:0,correct:0,average_brier:null,compared_matches:0,paired_user_correct:0,model_correct:0,paired_user_brier:null,model_brier:null}}
  else if(path==='/api/profile'){if(method==='PUT')profile={...profile,...route.request().postDataJSON()};data=profile}
  else {const f=fixtures.find(f=>path.includes('/'+f.match_id+'/'));if(!f)throw Error(path)
   if(path.endsWith('/prediction')){Object.assign(f,route.request().postDataJSON(),{state:'predicted'});data=f}
   if(path.endsWith('/reveal')){if(f.status!=='FINISHED'){f.state=f.official_pick?'revealed':'forfeited';f.revealed_at=new Date().toISOString()};data=model;modelReads.push(f.match_id)}
   if(path.endsWith('/model')){assert.ok((f.status==='FINISHED'&&f.home_goals!=null&&f.away_goals!=null)||f.revealed_at);data=model;modelReads.push(f.match_id)}
  }
  await route.fulfill({json:data})
 })
 await page.goto('http://127.0.0.1:5179')
 const card=page.locator('article').first()
 await card.getByRole('button',{name:'Make my prediction'}).waitFor()
 assert.equal(await page.getByRole('slider').count(),0)
 assert.equal(modelReads.filter(id=>id<=4).length,0)
 assert.equal(await page.locator('.crest-fallback').count(),1)
 await page.locator('img.crest').first().evaluate(img=>img.dispatchEvent(new Event('error')))
 assert.equal(await page.locator('.crest-fallback').count(),2)
 await card.getByRole('button',{name:'Make my prediction'}).click()
 assert.equal(await card.getByRole('slider').count(),2)
 const nums=card.locator('input[type=number]')
 // Empty drafts never change the distribution and cannot be submitted with Enter.
 await nums.nth(0).fill('')
 assert.equal(await nums.nth(0).inputValue(),'')
 assert.equal(await card.getByRole('slider').first().getAttribute('aria-valuenow'),'34')
 await nums.nth(0).press('Enter')
 assert.equal(fixtures[0].official_pick,null)
 await nums.nth(0).press('Tab')
 assert.equal(await nums.nth(0).inputValue(),'34')
 await nums.nth(0).fill('');await nums.nth(0).pressSequentially('50')
 assert.equal(await nums.nth(0).inputValue(),'50')
 await nums.nth(0).fill('101');assert.equal(await nums.nth(0).inputValue(),'100')
 await nums.nth(0).fill('-3');assert.equal(await nums.nth(0).inputValue(),'0')
 await nums.nth(0).fill('33.6');assert.equal(await nums.nth(0).inputValue(),'34')
 assert.equal(await nums.evaluateAll(inputs=>inputs.reduce((sum,i)=>sum+Number(i.value),0)),100)
 await card.getByRole('button',{name:'Cancel',exact:true}).click()
 await card.getByRole('button',{name:'Make my prediction'}).click()
 const bar=await card.locator('.probability-bar').boundingBox()
 const handle=await card.getByRole('slider').nth(1).boundingBox()
 await page.mouse.move(handle.x+handle.width/2,handle.y+10);await page.mouse.down()
 await page.mouse.move(bar.x-30,bar.y+10,{steps:5});await page.mouse.up()
 assert.deepEqual(await nums.evaluateAll(inputs=>inputs.map(i=>Number(i.value))),[34,0,66])
 // Touch input uses the same pointer capture path as mouse dragging.
 const touch=await page.context().newCDPSession(page)
 const firstHandle=await card.getByRole('slider').first().boundingBox()
 await touch.send('Input.dispatchTouchEvent',{type:'touchStart',touchPoints:[{x:firstHandle.x+firstHandle.width/2,y:firstHandle.y+10}]})
 await touch.send('Input.dispatchTouchEvent',{type:'touchMove',touchPoints:[{x:bar.x,y:bar.y+10}]})
 await touch.send('Input.dispatchTouchEvent',{type:'touchEnd',touchPoints:[]})
 assert.equal(await nums.nth(0).inputValue(),'0')
 await card.getByRole('button',{name:'Cancel',exact:true}).click()
 await card.getByRole('button',{name:'Make my prediction'}).click()

 await nums.nth(0).fill('50');await nums.nth(2).fill('25')
 assert.deepEqual(await nums.evaluateAll(inputs=>inputs.map(i=>Number(i.value))),[50,25,25])
 await card.getByRole('slider').first().press('End')
 assert.deepEqual(await nums.evaluateAll(inputs=>inputs.map(i=>Number(i.value))),[75,0,25])
 await card.getByRole('button',{name:'Cancel',exact:true}).click()
 await card.getByRole('button',{name:'Make my prediction'}).click()
 assert.equal(await nums.nth(0).inputValue(),'34')
 await nums.nth(2).fill('0');await nums.nth(0).fill('50')
 await card.getByRole('combobox').selectOption('H')
 await card.getByRole('button',{name:'Save prediction'}).click()
 await card.getByRole('button',{name:'Edit prediction'}).waitFor()
 assert.equal(await card.getByRole('slider').count(),0)
 assert.equal(modelReads.filter(id=>id<=4).length,0)
 await card.getByRole('button',{name:'Edit prediction'}).click()
 assert.equal(await nums.nth(0).inputValue(),'50')
 await nums.nth(0).fill('80')
 await card.getByRole('button',{name:'Cancel',exact:true}).click()
 assert.equal(fixtures[0].home,50)
 await card.getByRole('button',{name:'Reveal model prediction'}).click()
 await card.getByRole('button',{name:'Confirm reveal'}).click()
 await card.locator('.model-panel h3').getByText('MODEL · HOME',{exact:true}).waitFor()

 assert.equal(await card.locator('.badge').innerText(),'Locked')
 assert.equal(await card.getByRole('button',{name:'Edit prediction'}).count(),0)
 assert.equal(await card.getByRole('slider').count(),0)
 // Completed matches load model probabilities without revealing or creating entries.
 for(const [index,status] of [[4,'Correct'],[5,'Incorrect'],[6,'Expired'],[7,'Forfeited'],[8,'Correct'],[9,'Locked'],[10,'Locked']]){
  const match=page.locator('article').nth(index)
  assert.equal(await match.locator('.badge').innerText(),status)
  assert.equal(await match.getByRole('slider').count(),0)
  if(index<8)await match.locator('.model-panel').waitFor()
  if(index===6||index===7)assert.equal(await match.locator('.your-call').count(),0)
  const edge=await match.evaluate(el=>getComputedStyle(el).boxShadow)
  assert.equal(edge!=='none',status==='Correct'||status==='Incorrect')
 }
 assert.equal(fixtures.find(f=>f.match_id===7).revealed_at,null)
 assert.equal(fixtures.find(f=>f.match_id===7).state,'missed')
 assert.equal(modelReads.includes(10)||modelReads.includes(11),false)
 assert.equal(await page.locator('article').nth(8).getByText('No stored model prediction is available for this fixture.').count(),1)
 const forfeit=page.locator('article').nth(2)
 await forfeit.getByRole('button',{name:'Reveal model prediction'}).click()
 await forfeit.getByRole('button',{name:'Confirm reveal'}).click()
 await forfeit.locator('.badge.forfeited').getByText('Forfeited',{exact:true}).waitFor()
 assert.equal(await forfeit.getByRole('slider').count(),0)
 assert.equal(await forfeit.getByRole('button',{name:'Make my prediction'}).count(),0)
 await page.getByRole('button',{name:'Performance',exact:true}).click()
 assert.deepEqual(await page.locator('thead th').allTextContents(),['MW','Match','Result','Your pick','Your Brier','Model Brier'])
 assert.equal(await page.locator('tbody tr').first().locator('td').first().innerText(),'7')
 for(const width of [1600,768,390]){await page.setViewportSize({width,height:1000});await checkStyles('Performance '+width)}
 await page.getByRole('button',{name:'Competitions',exact:true}).click()
 for(const width of [1600,390]){await page.setViewportSize({width,height:1000});await checkStyles('Competitions '+width)}
 await page.setViewportSize({width:1600,height:1000})
 await page.getByRole('button',{name:'Profile',exact:true}).click()
 await page.getByLabel('Display name').fill('Test Player')
 await page.getByRole('button',{name:'Save display name'}).click()
 await page.getByText('Display name saved.',{exact:true}).waitFor()
 assert.equal(profile.display_name,'Test Player')
 for(const width of [1600,768,390]){await page.setViewportSize({width,height:1000});await checkStyles('Profile '+width)}
 await page.setViewportSize({width:1600,height:1000})
 await page.getByRole('button',{name:'Home',exact:true}).click()
 await page.locator('article').nth(1).getByRole('button',{name:'Make my prediction'}).click()
 if(process.env.TOUCHLINE_SCREENSHOTS)await page.locator('article').nth(4).screenshot({path:process.env.TOUCHLINE_SCREENSHOTS+'/touchline-phase2-card.png'})
 const desktop=await page.locator('.match-grid').first().evaluate(el=>getComputedStyle(el).gridTemplateColumns)
 assert.equal(desktop.split(' ').length,2)
 if(process.env.TOUCHLINE_SCREENSHOTS)await page.screenshot({path:process.env.TOUCHLINE_SCREENSHOTS+'/touchline-desktop.png',fullPage:true})
 for(const width of [1800,1600,1200,1001,1000,768,760,480,390,320]){
  await page.setViewportSize({width,height:900})
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),`Overflow at ${width}`)
  assert.equal((await page.locator('.match-grid').first().evaluate(el=>getComputedStyle(el).gridTemplateColumns)).split(' ').length,width>1000?2:1)
  await checkStyles('Home '+width)
  const alignment=await page.locator('article').nth(4).evaluate(el=>{
   const user=[...el.querySelectorAll('.your-call .prediction-probs>div')]
   const model=[...el.querySelectorAll('.model-probs>div')]
   return {offsets:user.map((cell,i)=>Math.abs(cell.getBoundingClientRect().x-model[i].getBoundingClientRect().x)),
    userSize:parseFloat(getComputedStyle(user[0].querySelector('strong')).fontSize),
    modelSize:parseFloat(getComputedStyle(model[0].querySelector('strong')).fontSize)}
  })
  assert.ok(alignment.offsets.every(offset=>offset<1),'Probability columns must align')
  assert.ok(alignment.userSize>alignment.modelSize,'User prediction must remain dominant')
 }
 if(process.env.TOUCHLINE_SCREENSHOTS){await page.screenshot({path:process.env.TOUCHLINE_SCREENSHOTS+'/touchline-mobile.png',fullPage:true});await page.locator('article').nth(4).screenshot({path:process.env.TOUCHLINE_SCREENSHOTS+'/touchline-phase2-mobile-card.png'})}
 const previouslyOpen=fixtures[3]
 Object.assign(previouslyOpen,{status:'FINISHED',state:'missed',home_goals:0,away_goals:0})
 await page.getByRole('combobox',{name:'Matchweek',exact:true}).selectOption('12')
 const newlyFinished=page.locator('article').filter({hasText:'Unknown Club'})
 await newlyFinished.locator('.model-panel').waitFor()
 assert.equal(await newlyFinished.locator('.badge').innerText(),'Expired')
 assert.equal(previouslyOpen.revealed_at,null)
 assert.equal(await newlyFinished.getByRole('button',{name:'Reveal model prediction'}).count(),0)
 // How It Works demos run locally: no API requests, and they never touch real predictions.
 await page.setViewportSize({width:1600,height:1000})
 const requestsBefore=modelReads.length, savedBefore=JSON.stringify(fixtures)
 await page.getByRole('button',{name:'How It Works',exact:true}).click()
 await page.getByRole('heading',{name:'Two models. One prediction.'}).waitFor()
 const demoOdds=page.locator('.demo .model-probs strong')
 assert.deepEqual(await demoOdds.allTextContents(),['44.4%','24.5%','31.1%'])
 await page.getByRole('slider',{name:/Man Utd goal estimate/}).fill('3.5')
 assert.notEqual(await demoOdds.first().innerText(),'44.4%')
 await page.getByRole('button',{name:'Chelsea 95%',exact:true}).click()
 assert.deepEqual(await page.locator('.brier-results strong').allTextContents(),['1.844','1.864','0.004'])
 assert.equal(modelReads.length,requestsBefore)
 assert.equal(JSON.stringify(fixtures),savedBefore)
 for(const width of [1600,1200,1000,768,760,480,390,320]){
  await page.setViewportSize({width,height:900})
  assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=window.innerWidth),`How It Works overflow at ${width}`)
  if(process.env.TOUCHLINE_SCREENSHOTS&&(width===1600||width===390))await page.screenshot({path:`${process.env.TOUCHLINE_SCREENSHOTS}/touchline-how-it-works-${width}.png`,fullPage:true})
 }
 await page.setViewportSize({width:1600,height:1000})
 await page.getByRole('button',{name:'Start predicting'}).last().click()
 await page.getByRole('heading',{name:/Matchweek/}).waitFor()
 // Login uses the same global styles but no authenticated session.
 const login=await browser.newPage()
 await login.route('**/*',route=>{
  const url=new URL(route.request().url())
  if(url.hostname!=='127.0.0.1')return route.abort()
  if(url.pathname==='/api/config')return route.fulfill({json:{supabase_url:'https://touchline-test.supabase.co',supabase_key:'sb_publishable_test'}})
  return route.continue()
 })
 await login.goto('http://127.0.0.1:5179')
 await login.getByRole('button',{name:'Sign in',exact:true}).waitFor()
 for(const width of [1600,768,390,320]){await login.setViewportSize({width,height:1000});await checkStyles('Login '+width,login)}
 await login.close()
 assert.deepEqual(errors,[])
 console.log('Browser smoke passed: editing, reveal/locking, finished-model visibility, statuses, MW history, profiles, crests and aligned responsive layouts.')
} finally {await browser?.close();await server.close()}
