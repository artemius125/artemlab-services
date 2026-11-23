import importlib.util,os,sys,tempfile,unittest
from pathlib import Path
spec=importlib.util.spec_from_file_location('service_control',Path(__file__).resolve().parents[1]/'mac-services/service-control.py')
policy=importlib.util.module_from_spec(spec);spec.loader.exec_module(policy)
class FactoryPolicy(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
  self.program=Path(self.tmp.name)/'script with spaces.py';self.program.write_text('print("test")')
  self.data={'name':'Мой сервер','program':str(self.program),'working_dir':self.tmp.name,'runtime':'python','arguments':['--title','two words','$(not-a-shell-command)'],'port':9001,'autostart':True}
 def test_python_keeps_arguments_separate_and_does_not_eval_shell(self):
  name,args,cwd,port,auto=policy.validate_request(self.data)
  self.assertEqual(args[:4],['/opt/local/bin/python3.12','-B','-u',str(self.program)])
  self.assertEqual(args[-2:],['two words','$(not-a-shell-command)']);self.assertTrue(auto)
 def test_shell_uses_file_instead_of_command_string(self):
  self.data['runtime']='shell';args=policy.validate_request(self.data)[1]
  self.assertEqual(args[:2],['/bin/bash',str(self.program)]);self.assertNotIn('-c',args)
 def test_privilege_fields_are_not_accepted_as_job_configuration(self):
  self.data.update(UserName='root',Label='com.apple.launchd',ProgramArguments=['/bin/sh','-c','bad'])
  result=policy.validate_request(self.data)
  self.assertEqual(result[1][0],'/opt/local/bin/python3.12');self.assertNotIn('root',repr(result))
 def test_malformed_or_unbounded_input_is_rejected(self):
  for key,value in [('name','bad\nname'),('name','x'*81),('runtime','root-shell'),('program','relative.py'),('arguments','--not-array'),('arguments',['a\0b']),('arguments',['a']*129),('port',22),('port',True),('autostart','yes'),('working_dir','relative')]:
   d=dict(self.data);d[key]=value
   with self.subTest(key=key,value=repr(value)[:35]),self.assertRaises(ValueError):policy.validate_request(d)
 def test_editor_accepts_only_operator_or_a_new_dedicated_identity(self):
  for mode in ('operator', 'dedicated'):
   policy.validate_request(dict(self.data, execution_account=mode))
  for mode in ('root', 'another-local-user', {'uid': 0}, None):
   with self.subTest(mode=mode),self.assertRaises(ValueError):
    policy.validate_request(dict(self.data, execution_account=mode))

 def test_dedicated_plan_grants_read_only_source_and_separate_writable_data(self):
  from types import SimpleNamespace
  root = Path(self.tmp.name).resolve()
  project = root/'Project'
  project.mkdir()
  source = project/'serve.py'
  source.touch()
  (project/'.git').mkdir()
  (project/'.git/config').touch()
  unrelated = root/'unrelated'
  unrelated.touch()
  (project/'link.py').symlink_to(unrelated)
  base = root/'Servers/Custom/service'
  (base/'Data').mkdir(parents=True)
  data = dict(self.data, program=str(source), working_dir=str(project), interpreter=sys.executable)
  owner = SimpleNamespace(pw_dir=str(root), pw_uid=source.stat().st_uid)
  plan = policy.service_access.access_plan(data, base, owner, {})
  rights = dict(plan['paths'])
  self.assertEqual(rights[str(source)], policy.service_access.READ)
  self.assertIn('delete_child', rights[str(base/'Data')])
  self.assertNotIn(str(unrelated), rights)
  self.assertNotIn(str(project/'.git/config'), rights)
  self.assertNotIn(str(project/'link.py'), rights)

 def test_dedicated_plan_rejects_the_home_directory_as_a_project(self):
  from types import SimpleNamespace
  root = Path(self.tmp.name).resolve()
  base = root/'Servers/Custom/service'
  (base/'Data').mkdir(parents=True)
  owner = SimpleNamespace(pw_dir=str(root), pw_uid=base.stat().st_uid)
  with self.assertRaises(ValueError):
   policy.service_access.dedicated_paths(self.data, base, owner)

 def test_binary_needs_execute_permission(self):
  self.data['runtime']='executable'
  with self.assertRaises(ValueError):policy.validate_request(self.data)
  self.program.chmod(0o700);self.assertEqual(policy.validate_request(self.data)[1][0],str(self.program))

 def test_failed_update_restores_runtime_job_policy_and_running_state(self):
  from unittest.mock import patch
  from types import SimpleNamespace
  import plistlib
  base=Path(self.tmp.name);job=base/'service.plist';runtime=base/'Runtime.plist';boot=base/'boot.plist'
  job.write_bytes(b'old job');runtime.write_bytes(b'old private runtime');runtime.chmod(0o600)
  boot.write_bytes(plistlib.dumps({'service':False}));calls=[]
  def launch(*args):
   calls.append(args);return SimpleNamespace(returncode=0,stdout='')
  user=SimpleNamespace(pw_uid=os.getuid(),pw_gid=os.getgid())
  with patch.object(policy,'BOOT_POLICY',boot),patch.object(policy,'launch',side_effect=launch),patch.object(os,'seteuid'),patch.object(os,'setegid'):
   with self.assertRaisesRegex(RuntimeError,'synthetic start failure'):
    with policy.service_transaction(job,runtime,user,'service',True,True):
     job.write_bytes(b'new job');runtime.write_bytes(b'new runtime');boot.write_bytes(plistlib.dumps({'service':True}))
     raise RuntimeError('synthetic start failure')
  self.assertEqual(job.read_bytes(),b'old job');self.assertEqual(runtime.read_bytes(),b'old private runtime')
  self.assertEqual(plistlib.loads(boot.read_bytes()),{'service':False})
  self.assertIn(('unload',str(job)),calls);self.assertEqual(calls[-2:],[('load',str(job)),('start','service')])
 def test_bad_job_does_not_hide_valid_jobs(self):
  from unittest.mock import patch
  import plistlib
  base=Path(self.tmp.name);valid=base/'home.artemlab.good.plist'
  valid.write_bytes(plistlib.dumps({'Label':'home.artemlab.good'}));valid.chmod(0o644)
  (base/'home.artemlab.broken.plist').write_bytes(b'broken XML')
  (base/'home.artemlab.array.plist').write_bytes(plistlib.dumps(['not a job']))
  (base/'home.artemlab.link.plist').symlink_to(valid)
  original=os.fstat
  def root_owned(fd):
   values=list(original(fd));values[4]=0;return os.stat_result(values)
  with patch.object(policy,'BASE',base),patch.object(os,'fstat',side_effect=root_owned):
   self.assertEqual(set(policy.read_jobs()),{'home.artemlab.good'})
