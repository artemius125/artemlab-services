#!/opt/local/bin/python3.12
"""OS launch wrapper: add the existing TLS certificate without modifying app code.
CloudPub's preserved HTTPS registration sends TLS records through the channel.
"""
from pathlib import Path
import ssl,sys,os
base=Path(os.environ.get('ARTEMLAB_TASK_ROOT',str(Path.home()/'Servers'/'Task Tracker')))
sys.path.insert(0,str(Path(__file__).resolve().parent))
sys.path.insert(0,str(base/'Source/server'))
import server as application
import agent
from local_journal import install as install_local_journal
install_local_journal(agent)
Original=application.Application
class TLSApplication(Original):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version=ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(base/'Config/server.crt',base/'Config/server.key')
        self.socket=context.wrap_socket(self.socket,server_side=True)
application.Application=TLSApplication
application.main()
