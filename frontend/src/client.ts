import { createClient, type SupabaseClient } from '@supabase/supabase-js'
export let auth: SupabaseClient
export async function initialize() {
  const response = await fetch('/api/config')
  const config = await response.json()
  if (!response.ok) throw new Error(config.detail || 'Backend configuration unavailable')
  auth = createClient(config.supabase_url, config.supabase_key, {auth:{persistSession:true,autoRefreshToken:true,detectSessionInUrl:true}})
  return auth
}
export async function api<T>(path:string, method='GET', body?:unknown):Promise<T> {
  const {data:{session}} = await auth.auth.getSession()
  if (!session) throw new Error('Please sign in again.')
  const response = await fetch('/api'+path,{method,headers:{'Authorization':'Bearer '+session.access_token,'Content-Type':'application/json'},body:body===undefined?undefined:JSON.stringify(body)})
  const data = await response.json()
  if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : Array.isArray(data.detail) ? data.detail.map((e:{msg:string})=>e.msg).join('; ') : 'Request failed. Please retry.')
  return data
}
