#!/opt/local/bin/python3.12
"""Launch Task Tracker with the HTTPS and verified local journal settings."""
import inspect
import os
from pathlib import Path
import ssl
import sys

base = Path(os.environ.get('ARTEMLAB_TASK_ROOT', str(Path.home() / 'Servers' / 'Task Tracker')))
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(base/'Source/server'))

import server as application

cert = base/'Config/server.crt'
key = base/'Config/server.key'
journal_ca = os.environ.get('ARTEMLAB_JOURNAL_CERT', str(Path.home() / 'Servers/Voice Journal/Config/server.crt'))
if 'argv' in inspect.signature(application.main).parameters:
    application.main([*sys.argv[1:], '--cert', str(cert), '--key', str(key),
                      '--journal-ca', journal_ca,
                      '--journal-public-url', 'https://serenely-prospering-planthopper.cloudpub.ru',
                      '--journal-internal-url', 'https://voice-journal:8787',
                      '--journal-connect-host', '127.0.0.1'])
else:
    # An independently installed pre-configuration Task Tracker still uses the
    # old integration until its application source is updated.
    import agent
    from local_journal import install as install_local_journal

    install_local_journal(agent, certificate=journal_ca)

    class LegacyTLSApplication(application.Application):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(cert, key)
            self.socket = context.wrap_socket(self.socket, server_side=True)

    application.Application = LegacyTLSApplication
    application.main()
