// Adapted from Paul Thrasher's Guildworks/Hermes #173627 integration fixture
// (9d5d432fa8, tests/gateway/guildworks_push_fixture.mjs, MIT).
// Ephemeral Guildworks server for stock-host testing; no provider, callback or email setup.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {createInterface} from 'node:readline';
import {pathToFileURL} from 'node:url';
import path from 'node:path';

const [root,stateDir,receiverPath='/mcp']=process.argv.slice(2);
assert.ok(['/mcp','/mcp/hermes'].includes(receiverPath));
const load=relative=>import(pathToFileURL(path.join(root,relative)));
const {loadHostedRuntimeConfig,openHostedRuntime}=await load('src/hosted-runtime.js');
const {composeHostedOnboarding}=await load('src/onboarding/runtime-composition.mjs');
const {startHostedServer}=await load('src/hosted-server.js');
const origin='https://gw-gateway-fixture.test';
const scopes=['events:read','events:subscribe'];
// Event advertisement requires configured custody. Only a synthetic fixture key is used.
const runtime=openHostedRuntime(loadHostedRuntimeConfig({GW_HOSTED_STATE_DIR:stateDir,GW_PUBLIC_ORIGIN:origin,
  GW_HOSTED_PROVIDER_KEY:'ab'.repeat(32)}));
const {mcpHandler,party}=await composeHostedOnboarding(runtime,origin,{party:true});
const {state}=runtime;
state.tenants.addTenant('ws');
state.tenants.addTenant('other-ws');
const identity=subject=>({issuer:'https://accounts.google.com',subject});
const alice=identity('alice-fixture'), bob=identity('bob-fixture');
for(const actor of [alice,bob]) state.tenants.bind('ws',actor,'owner');
const owner=()=>({subjectId:state.tenants.resolve(alice).subjectId,tenantId:'ws'});
runtime.grantCheck=()=>null;
let serial=0;
const call=async(route,body,headers={})=>{
  const fetchHeaders={accept:'application/json, text/event-stream',...headers};
  if(body!==undefined) fetchHeaders['content-type']??='application/json';
  const response=await mcpHandler(new Request(`${origin}${route}`,{headers:fetchHeaders,
    method:body===undefined?'GET':'POST',body:typeof body==='string'?body:JSON.stringify(body)}),{remoteAddress:'127.0.0.1'});
  const text=await response.text();
  return JSON.parse(text.match(/^data: (.*)$/m)?.[1]??text);
};
async function connect(actor,name,port,route='/mcp'){
  const auth={cookie:state.sessions.issue(state.tenants.resolve(actor)).cookie,origin};
  const client=await call('/oauth/register',{client_name:'Hermes gateway fixture',redirect_uris:[`http://127.0.0.1:${port}/callback`]});
  const verifier='x'.repeat(43);
  const scope={client_id:client.client_id,redirect_uri:client.redirect_uris[0],resource:`${origin}${route}`};
  const authorize=new URLSearchParams({...scope,code_challenge:createHash('sha256').update(verifier).digest('base64url'),
    code_challenge_method:'S256',response_type:'code',scope:scopes.join(' ')});
  const consent=await call(`/oauth/authorize?${authorize}`,undefined,auth);
  const decision=await call('/oauth/decision',{agentName:name,choice:consent.choices.find(c=>c.create).choice,
    csrf:consent.csrf,decision:'allow',requestId:consent.requestId,scopes,untilMs:86_400_000},auth);
  const code=new URL(decision.redirectTo).searchParams.get('code');
  const token=await call('/oauth/token',new URLSearchParams({...scope,code,code_verifier:verifier,grant_type:'authorization_code'}).toString(),
    {'content-type':'application/x-www-form-urlencoded'});
  assert.ok(token.access_token);
  async function tool(name,args={}){
    const reply=await call(route,{id:++serial,jsonrpc:'2.0',method:'tools/call',params:{name,arguments:args}},
      {authorization:`Bearer ${token.access_token}`,'mcp-protocol-version':'2025-06-18'});
    assert.ok(reply.result && !reply.result.isError,JSON.stringify(reply));
    return JSON.parse(reply.result.content[0].text);
  }
  return {id:(await tool('gw_access_extension_status')).you.agentId,token,tool};
}
const sender=await connect(alice,'Sender',1111), receiver=await connect(bob,receiverPath==='/mcp'?'Receiver':'Hermes',2222,receiverPath);
assert.notEqual(state.tenants.resolve(alice).subjectId,state.tenants.resolve(bob).subjectId);
assert.notEqual(sender.id,receiver.id);
const {projectId}=party.configureCollaboration(owner,{members:[sender.id,receiver.id],name:'Isolated wake test',
  resources:[{operation:'github.pulls.list',resource:{repositoryId:101}}]});
const streams=[], attempts=[], inboxCalls=[];
const replacementRefusals=[];
let redirectEnabled=false, redirects=0, redirectTargetHits=0;
const EXTENSION='io.modelcontextprotocol/events';
function assertBeta(params) {
  assert.ok(Object.hasOwn(params._meta['io.modelcontextprotocol/clientCapabilities'].extensions, EXTENSION));
}
const observedMcp=async(req,...args)=>{
  const pathname=new URL(req.url).pathname;
  if (pathname==='/mcp/redirect-target') {
    redirectTargetHits++;
    return new Response(null,{status:404});
  }
  if(receiverPath!=='/mcp'&&req.method==='POST') assert.equal(pathname,receiverPath);
  if(req.headers.get('mcp-method')==='initialize') {
    if(redirectEnabled) {
      redirects++;
      return new Response(null,{status:307,headers:{location:'/mcp/redirect-target'}});
    }
    if(receiverPath!=='/mcp'&&req.headers.get('authorization')===`Bearer ${sender.token.access_token}`) {
      const response=await mcpHandler(req,...args);
      assert.equal(response.status,401);
      replacementRefusals.push(response.status);
      // Keep the hosted server's synthetic public origin out of SDK discovery requests.
      return new Response(null,{status:401});
    }
  }
  if(req.method==='POST'&&req.headers.get('mcp-method')==='events/list') {
    assertBeta((await req.clone().json()).params);
  }
  if(req.method==='POST'&&req.headers.get('mcp-method')==='events/stream') {
    const {params}=await req.clone().json();
    assertBeta(params);
    assert.equal(req.headers.get('mcp-name'),'guildworks.agent.updated');
    const authorized=req.headers.get('authorization');
    const actor=authorized===`Bearer ${receiver.token.access_token}`?'receiver':
      authorized===`Bearer ${sender.token.access_token}`?'sender':'unknown';
    const response=await mcpHandler(req,...args);
    const opened=response.headers.get('content-type')==='text/event-stream';
    attempts.push({actor,agent:params.arguments.agentId,opened,cursor:params.cursor});
    if(opened) streams.push(params.cursor);
    return response;
  }
  if(req.method==='POST'&&req.headers.get('authorization')===`Bearer ${receiver.token.access_token}`) {
    const rpc=await req.clone().json();
    if(rpc.method==='tools/call'&&rpc.params?.name==='gw_for_you') inboxCalls.push(true);
  }
  return mcpHandler(req,...args);
};
const server=await startHostedServer({origin,state,mcpHandler:observedMcp});
const out=data=>console.log(JSON.stringify(data));
// The harness reads this once over a private subprocess pipe and never logs it.
out({url:`${server.address}${receiverPath}`,host:new URL(origin).host,receiver:receiver.id,sender:sender.id,
  token:receiver.token,senderToken:sender.token,projectId});
const submit=async(requestId,to=receiver.id)=>await sender.tool('gw_tasks_submit',{contextRevision:'fixture',
    instruction:'Return the fixture result.',projectId,requestId,to});
try{
  for await(const line of createInterface({input:process.stdin})){
    const cmd=JSON.parse(line);
    if(cmd.action==='submit') out(await submit(cmd.id));
    if(cmd.action==='get') out(await sender.tool('gw_tasks_get',{taskId:cmd.id}));
    if(cmd.action==='streams') out(streams);
    if(cmd.action==='stream-attempts') out(attempts);
    if(cmd.action==='replacement-refusals') out(replacementRefusals.length);
    if(cmd.action==='redirect-on') { redirectEnabled=true; out(true); }
    if(cmd.action==='redirect-off') { redirectEnabled=false; out({redirects,redirectTargetHits}); }
    if(cmd.action==='streams-open') out(mcpHandler.hostEvents.streamsOpen('ws',receiver.id));
    if(cmd.action==='inbox-calls') out(inboxCalls.length);
    if(cmd.action==='other') {
      runtime.agentUpdates.emit({agentIds:[sender.id],kind:'tasks',tenantId:'ws',wakeAgentIds:[sender.id]});
      runtime.agentUpdates.emit({agentIds:[receiver.id],kind:'tasks',tenantId:'other-ws',wakeAgentIds:[receiver.id]});
      out(true);
    }
    if(cmd.action==='disconnect') {
      mcpHandler.hostEvents.drain();
      const task=await submit(cmd.id);
      assert.equal(mcpHandler.hostEvents.streamsOpen('ws',receiver.id),0);
      mcpHandler.hostEvents.resume();
      out(task);
    }
    if(cmd.action==='quit') break;
  }
}finally{
  await server.close();
  mcpHandler.liveUpdates.close();
  runtime.close();
}