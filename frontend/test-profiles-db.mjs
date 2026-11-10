import { PGlite } from '@electric-sql/pglite'
import { readFile } from 'node:fs/promises'
import assert from 'node:assert/strict'
for(const roles of [false,true]){
  const db=new PGlite()
  if(roles)await db.exec('CREATE ROLE anon; CREATE ROLE authenticated;')
  await db.exec(await readFile(new URL('../migrations/003_profiles.sql',import.meta.url),'utf8'))
  const u='00000000-0000-0000-0000-000000000001',v='00000000-0000-0000-0000-000000000002'
  await db.query('INSERT INTO profiles(user_id,display_name) VALUES ($1,$3),($2,$3)',[u,v,'Same name'])
  await assert.rejects(()=>db.query('INSERT INTO profiles(user_id) VALUES ($1)',[u]))
  for(const name of ['', 'x'.repeat(51), ' Name ', 'bad\nname'])await assert.rejects(()=>db.query('UPDATE profiles SET display_name=$1',[name]))
  await db.query('UPDATE profiles SET display_name=NULL WHERE user_id=$1',[u])
  if(roles){
    await db.exec('SET ROLE authenticated')
    await assert.rejects(()=>db.query('SELECT * FROM profiles'))
    await assert.rejects(()=>db.query('UPDATE profiles SET display_name=$1',['intruder']))
    await db.exec('RESET ROLE; SET ROLE anon')
    await assert.rejects(()=>db.query('SELECT * FROM profiles'))
  }
  await db.close()
}
console.log('Profile migration passed with and without Supabase roles; browser access denied.')
