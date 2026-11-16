#!/opt/local/bin/python3.12 -I
"""Read a portable declaration, never execute it or infer a database password."""
from pathlib import Path
import json
import os
import plistlib
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import service_runtime

def load(folder):
    folder=Path(folder).resolve()
    source=folder/'ArtemLab.json'
    if source.stat().st_size>32768:raise ValueError('Описание проекта слишком большое.')
    data=json.loads(source.read_text(encoding='utf-8'))
    if not isinstance(data,dict)or data.get('version')!=1:raise ValueError('Нужен объект JSON с version: 1.')
    allowed={'version','name','program','runtime','arguments','port','environment','dependencies','connections','interpreter','requirements','data_directory','origin_protocol','origin_ca'}
    if set(data)-allowed:raise ValueError('Неизвестные поля в ArtemLab.json. Проверьте описание формата.')
    def path(value):
        if not isinstance(value,str)or'\0'in value:raise ValueError('Некорректный путь.')
        return str((folder/value).resolve())
    data.update(working_dir=str(folder),program=path(data.get('program','')),runtime=data.get('runtime','python'))
    data['interpreter']=path(data['interpreter'])if data.get('interpreter')else'/opt/local/bin/python3.12'
    data['requirements']=path(data['requirements'])if data.get('requirements')else''
    data['origin_ca']=path(data['origin_ca'])if data.get('origin_ca')else''
    data.setdefault('origin_protocol','http')
    data['data_directory']=path(data['data_directory'])if data.get('data_directory')else''
    data.setdefault('environment','');data.setdefault('dependencies',[]);data.setdefault('connections',[]);data.setdefault('arguments',[]);data.setdefault('port',0)
    if not isinstance(data.get('name'),str)or not 1<=len(data['name'].strip())<=80:raise ValueError('Укажите название до 80 символов.')
    if data['runtime']not in('python','shell','executable')or not Path(data['program']).is_file():raise ValueError('Проверьте тип и файл запуска.')
    if not isinstance(data['arguments'],list)or len(data['arguments'])>128 or any(not isinstance(x,str)or'\0'in x or'\n'in x or len(x)>4096 for x in data['arguments']):raise ValueError('Аргументы должны быть массивом строк.')
    if type(data['port'])is not int or(data['port']!=0 and not 1024<=data['port']<=65535):raise ValueError('Проверьте локальный порт.')
    service_runtime.configuration(data)
    return dict(data,ok=True)
if __name__=='__main__':
    try:result=load(sys.argv[1])
    except (OSError,ValueError,TypeError,KeyError):result=dict(ok=False,message='Проверьте формат ArtemLab.json, пути к файлам и установленный интерпретатор.')
    sys.stdout.buffer.write(plistlib.dumps(result))
