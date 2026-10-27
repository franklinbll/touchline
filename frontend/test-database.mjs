// Isolated PostgreSQL WASM database. Never reads .env or connects to Supabase.
import { PGlite } from '@electric-sql/pglite'
import { readFile } from 'node:fs/promises'
import assert from 'node:assert/strict'
const db = new PGlite()
let checks=0
async function reject(sql,params=[]){await assert.rejects(()=>db.query(sql,params));checks++}
await db.exec(`CREATE ROLE anon; CREATE ROLE authenticated;
  CREATE SCHEMA auth;
  CREATE TABLE auth.users(id uuid PRIMARY KEY);
  CREATE FUNCTION auth.uid() RETURNS uuid LANGUAGE sql AS $$ SELECT nullif(current_setting('request.jwt.claim.sub',true),'')::uuid $$;
  CREATE TABLE public.model_predictions(match_id bigint PRIMARY KEY, home_win_probability double precision NOT NULL,draw_probability double precision NOT NULL,away_win_probability double precision NOT NULL,home_expected_goals double precision NOT NULL,away_expected_goals double precision NOT NULL,model_version text NOT NULL,generated_at timestamptz NOT NULL,kickoff_at timestamptz NOT NULL);
  INSERT INTO model_predictions VALUES (1,.5,.25,.25,1.5,1,'existing',now(),now()+interval '1 day');`)
const before=(await db.query('SELECT * FROM model_predictions')).rows
await db.exec(await readFile(new URL('../migrations/001_mvp.sql',import.meta.url),'utf8'))
assert.deepEqual((await db.query('SELECT * FROM model_predictions')).rows,before);checks++
const u='00000000-0000-0000-0000-000000000001', v='00000000-0000-0000-0000-000000000002'
await db.query('INSERT INTO auth.users VALUES ($1),($2)',[u,v])
await db.exec(`INSERT INTO fixtures(match_id,home_team_id,away_team_id,home_team,away_team,kickoff_at,lock_at,season,matchweek,original_matchweek,status)
  SELECT id,1,2,'Test home','Test away',now()+interval '1 day',now()+interval '1 day',2026,9,9,'TIMED' FROM generate_series(1,4) id;`)
const insert=`INSERT INTO user_predictions(user_id,match_id,home,draw,away,official_pick,submitted_at,updated_at) VALUES ($1,$2,$3,$4,$5,$6,clock_timestamp(),clock_timestamp())`
await db.query(insert,[u,1,60,20,20,'H']);checks++
await db.query('UPDATE user_predictions SET home=50,draw=25,away=25 WHERE user_id=$1 AND match_id=1',[u]);checks++
await reject(insert,[u,1,60,20,20,'H']) // unique user/match
await reject(insert,[v,1,60,20,30,'H']) // sum
await reject(insert,[v,1,60,20,20,'A']) // official winner
await reject(insert,[v,1,NaN,20,20,'H'])
await db.query('UPDATE user_predictions SET revealed_at=clock_timestamp() WHERE user_id=$1 AND match_id=1',[u])
await reject('UPDATE user_predictions SET home=70,draw=10,away=20 WHERE user_id=$1 AND match_id=1',[u])
await reject('UPDATE user_predictions SET revealed_at=NULL WHERE user_id=$1 AND match_id=1',[u])
await db.query('INSERT INTO user_predictions(user_id,match_id,revealed_at) VALUES ($1,1,clock_timestamp())',[v])
await reject('UPDATE user_predictions SET home=60,draw=20,away=20,official_pick=\'H\',submitted_at=clock_timestamp() WHERE user_id=$1 AND match_id=1',[v])
await db.exec("UPDATE fixtures SET lock_at=clock_timestamp()-interval '1 second' WHERE match_id=2")
await reject(insert,[u,2,60,20,20,'H'])
// A reveal after kickoff is allowed but never a retroactive prediction.
await db.query('INSERT INTO user_predictions(user_id,match_id,revealed_at) VALUES ($1,2,clock_timestamp())',[u]);checks++
await db.exec("UPDATE fixtures SET status='POSTPONED' WHERE match_id=3")
await reject(insert,[u,3,60,20,20,'H'])
await reject('UPDATE model_predictions SET home_win_probability=.7 WHERE match_id=1')
await reject('DELETE FROM model_predictions WHERE match_id=1')
await reject('TRUNCATE model_predictions')
await db.query("INSERT INTO model_predictions SELECT * FROM model_predictions WHERE match_id=1 ON CONFLICT(match_id) DO NOTHING")
assert.deepEqual((await db.query('SELECT * FROM model_predictions')).rows,before);checks++
// PostgreSQL RLS: only this user's states; zero direct fixture/model/write access.
await db.exec('GRANT USAGE ON SCHEMA auth TO authenticated; SET ROLE authenticated;')
await db.query("SELECT set_config('request.jwt.claim.sub',$1,false)",[u])
assert.equal((await db.query('SELECT * FROM user_predictions')).rows.length,2);checks++
await reject('SELECT * FROM model_predictions')
await reject('SELECT * FROM fixtures')
await reject(insert,[u,4,60,20,20,'H'])
await db.exec('RESET ROLE')
// Additive provenance migration preserves every existing model row.
await db.exec(await readFile(new URL('../migrations/002_prediction_provenance.sql',import.meta.url),'utf8'))
assert.deepEqual((await db.query('SELECT * FROM model_predictions')).rows,before);checks++
assert.equal((await db.query('SELECT * FROM prediction_provenance')).rows.length,0);checks++
const provenance=`INSERT INTO prediction_provenance
  SELECT match_id,generated_at-interval '1 second',generated_at-interval '2 seconds',generated_at,$1,'{}','previous_round_complete'
  FROM model_predictions WHERE match_id=$2`
await db.query(provenance,['a'.repeat(64),1]);checks++
await reject("UPDATE prediction_provenance SET release_reason='changed' WHERE match_id=1")
await reject('DELETE FROM prediction_provenance WHERE match_id=1')
await reject('TRUNCATE prediction_provenance')
await reject(provenance,['a'.repeat(64),1])
// A failed metadata insert rolls back the associated prediction too.
await db.exec('BEGIN')
await db.exec("INSERT INTO model_predictions SELECT 2,home_win_probability,draw_probability,away_win_probability,home_expected_goals,away_expected_goals,model_version,generated_at,kickoff_at FROM model_predictions WHERE match_id=1")
await reject(provenance,['bad-checksum',2])
await db.exec('ROLLBACK')
assert.equal((await db.query('SELECT * FROM model_predictions WHERE match_id=2')).rows.length,0);checks++
await reject("INSERT INTO prediction_provenance VALUES(2,now(),now()+interval '1 second',now(),'"+'a'.repeat(64)+"','{}','invalid chronology')")
for(const role of ['anon','authenticated']){
  await db.exec(`SET ROLE ${role}`)
  await reject('SELECT * FROM prediction_provenance')
  await reject(provenance,['a'.repeat(64),1])
  await db.exec('RESET ROLE')
}
await db.close()
console.log(`${checks} isolated PostgreSQL migration/constraint/RLS checks passed. No live database accessed.`)
