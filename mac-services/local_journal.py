"""Keep Task Tracker's journal reads on this Mac with verified original TLS.
Public configuration/phone URLs stay unchanged. No application source is edited.
"""
from pathlib import Path
import http.client,json,socket,ssl,urllib.parse,os
PUBLIC='https://serenely-prospering-planthopper.cloudpub.ru'
class LocalHTTPS(http.client.HTTPSConnection):
    def connect(self):
        self.sock=socket.create_connection(('127.0.0.1',8787),self.timeout)
        try:self.sock=self._context.wrap_socket(self.sock,server_hostname='voice-journal')
        except BaseException:self.sock.close();raise

def is_journal_url(url):
    try:
        value=urllib.parse.urlsplit(url)
        return value.scheme=='https'and value.hostname=='serenely-prospering-planthopper.cloudpub.ru'and value.port in(None,443)and not value.username and not value.password
    except ValueError:return False

def install(module,certificate=None):
    original=module.request_json
    cert=Path(certificate or os.environ.get('ARTEMLAB_JOURNAL_CERT',str(Path.home()/'Servers/Voice Journal/Config/server.crt')))
    def request(url,token,payload=None,ca_file=None):
        if not is_journal_url(url):return original(url,token,payload,ca_file)
        connection=None
        try:
            context=ssl.create_default_context(cafile=str(cert));context.minimum_version=ssl.TLSVersion.TLSv1_2
            connection=LocalHTTPS('voice-journal',8787,context=context,timeout=30)
            parsed=urllib.parse.urlsplit(url);path=parsed.path or'/'
            if parsed.query:path+='?'+parsed.query
            headers={'Authorization':'Bearer '+token,'Accept':'application/json'}
            body=None
            if payload is not None:body=json.dumps(payload,ensure_ascii=False).encode();headers['Content-Type']='application/json; charset=utf-8'
            connection.request('POST'if payload is not None else'GET',path,body=body,headers=headers)
            response=connection.getresponse();raw=response.read(2_000_001)
            if len(raw)>2_000_000:raise module.Problem(502,'Ответ журнала слишком большой.','upstream_response')
            if not 200<=response.status<300:raise module.Problem(502,'Локальный журнал ответил HTTP '+str(response.status)+'.','journal_http')
            return json.loads(raw)
        except module.Problem:raise
        except (OSError,ssl.SSLError,http.client.HTTPException,ValueError):
            # No insecure fallback and no detour through the public tunnel.
            raise module.Problem(502,'Нет проверенного локального соединения с журналом.','journal_local_unavailable')from None
        finally:
            if connection:connection.close()
    module.request_json=request
