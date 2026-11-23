"""Deployment identifiers for the apps managed by MacServices."""

APPLICATIONS = {
    'home.artemlab.voice-journal': {
        'id': 'journal', 'folder': 'Voice Journal', 'port': 8787,
        'databases': ('journal.sqlite3', 'journal.agent.sqlite3'),
        'url': 'https://serenely-prospering-planthopper.cloudpub.ru',
    },
    'home.artemlab.task-tracker': {
        'id': 'tasks', 'folder': 'Task Tracker', 'port': 8788,
        'databases': ('spisok.sqlite3',),
        'url': 'https://impolitely-believable-accentor.cloudpub.ru',
    },
    'home.artemlab.repovault': {
        'id': 'vault', 'folder': '', 'port': 18443,
        'databases': ('vault.sqlite3',),
        'url': 'https://stunningly-emulated-kestrel.cloudpub.ru',
    },
}
LABELS = {app['id']: label for label, app in APPLICATIONS.items()}
PORTS = {app['id']: app['port'] for app in APPLICATIONS.values()}
URLS = {app['id']: app['url'] for app in APPLICATIONS.values()}
