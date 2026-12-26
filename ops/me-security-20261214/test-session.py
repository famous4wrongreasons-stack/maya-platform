import subprocess,socket,time,urllib.request as u,urllib.error,json
with socket.socket() as s:
 s.bind(('127.0.0.1',0));base='127.0.0.1:'+str(s.getsockname()[1])
proc=subprocess.Popen(['/usr/local/bin/php8.2','-S',base,'test-session.php'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
def request(act,ref='init',cookie='',origin='https://malesthetic.pro',legacy=''):
 h={'Content-Type':'application/json','Origin':origin,'X-ME-Session':ref,'Cookie':cookie}
 if legacy:h['X-Session-Token']=legacy
 try:
  with u.urlopen(u.Request('http://'+base+'/?action='+act,data=b'{}',headers=h),timeout=3) as r:
   return (r.status,json.loads(r.read()),r.headers.get('Set-Cookie',''))
 except urllib.error.HTTPError as e:return (e.code,{},'')
try:
 time.sleep(.5)
 status,data,cookie=request('login')
 assert status==200 and data['token'].startswith('cookie1-') and 'z'*43 not in str(data)
 assert all(x in cookie.lower() for x in ('__host-me_session=','secure','httponly','samesite=lax','path=/'))
 ref=data['token']
 assert request('me',legacy='z'*43)[1]['cookie_ref']==ref
 assert request('chat',ref,cookie.split(';')[0])[1]['matched']
 assert request('report',ref,cookie,origin='https://example.org')[0]==403
 assert request('report',ref,'')[0]==401
 assert request('logout',ref,cookie)[2].lower().find('max-age=0')>0
 print('Private PHP fixture passed. Migration, login, chat, rejection and logout.')
finally:
 proc.terminate()
 proc.wait(timeout=3)
