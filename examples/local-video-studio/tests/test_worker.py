"""Local HTTP contract checks; no GPU, model or operator credential access."""
import json
import secrets
import sys
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch
import requests
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import worker

class WorkerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp=tempfile.TemporaryDirectory()
        cls.root=Path(cls.temp.name)
        (cls.root/'logs').mkdir()
        (cls.root/'ComfyUI/input').mkdir(parents=True)
        (cls.root/'ComfyUI/input/start.png').write_bytes(b'fixture')
        worker.ROOT=cls.root
        worker.TOKEN=secrets.token_urlsafe(32)
        cls.server=worker.ThreadingHTTPServer(('127.0.0.1',0),worker.Handler)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()
        cls.base='http://127.0.0.1:'+str(cls.server.server_port)
        cls.headers={'Authorization':'Bearer '+worker.TOKEN}

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();cls.thread.join();cls.temp.cleanup()

    def setUp(self):
        worker.jobs.clear()
        self.runner=patch.object(worker,'run_job')
        self.runner.start()
        self.addCleanup(self.runner.stop)

    def post(self,body):return requests.post(self.base+'/jobs',data=json.dumps(body),headers={**self.headers,'Content-Type':'application/json'},timeout=3)

    def test_auth_required_for_jobs(self):
        self.assertEqual(requests.post(self.base+'/jobs',json={},timeout=3).status_code,401)
        self.assertEqual(requests.get(self.base+'/jobs/unknown',timeout=3).status_code,401)
        self.assertEqual(requests.get(self.base+'/health',timeout=3).json(),{'status':'ok'})

    def test_malformed_body_rejected(self):
        for body in ([],None,{'scenes':[]},{'scenes':[{'prompt':'hi','narration':''}]},{'model':'unknown'}):
            with self.subTest(body=body):self.assertEqual(self.post(body).status_code,400)

    def test_large_body_rejected(self):
        self.assertEqual(self.post({'scenes':[{'prompt':'a'*21000,'narration':'hi'}]}).status_code,413)

    def test_i2v_paths_cannot_escape(self):
        for image in ('../start.png','C:/start.png','..\\start.png','missing.png','start.exe'):
            with self.subTest(image=image):self.assertEqual(self.post({'model':'wan22-i2v-q4','image':image}).status_code,400)

    def test_valid_submission_and_busy_restoration(self):
        with patch.object(worker,'run_job') as run:
            response=self.post({'model':'wan22-i2v-q4','image':'start.png','scenes':[{'prompt':'Sky','narration':'Hello'}]})
            self.assertEqual(response.status_code,202)
            jid=response.json()['id'];uuid.UUID(jid)
            self.assertEqual(json.loads((self.root/'logs'/f'{jid}-input.json').read_text())['image'],'start.png')
            self.assertEqual(self.post({}).status_code,409)
            worker.jobs[jid]['status']='restoring'
            self.assertEqual(self.post({}).status_code,409)

    def test_persisted_completed_job(self):
        jid=str(uuid.uuid4());result={'id':jid,'status':'completed'}
        (self.root/'logs'/f'{jid}-result.json').write_text(json.dumps(result))
        self.assertEqual(requests.get(self.base+'/jobs/'+jid,headers=self.headers,timeout=3).json(),result)
        self.assertEqual(requests.get(self.base+'/jobs/not-a-uuid',headers=self.headers,timeout=3).status_code,404)

    def test_credential_loading_fails_closed(self):
        with self.assertRaises(FileNotFoundError):worker.load_token()
        (self.root/'private').mkdir(exist_ok=True)
        p=self.root/'private/worker-token.txt';p.write_text('short')
        with self.assertRaises(ValueError):worker.load_token()
        p.unlink()

    def test_failed_renderer_restores_model_and_persists_failure(self):
        from unittest.mock import Mock
        self.runner.stop()
        data=self.root/'fake-data';(data/'servicehub').mkdir(parents=True,exist_ok=True)
        (data/'servicehub/servicehub.lock').write_text(json.dumps({'port':12345,'token':secrets.token_urlsafe(32)}))
        ready=[{'role':'chat','state':'ready','model_id':'fixture-model'}]
        server_states=iter([ready,[],ready])
        def get(url,**kwargs):
            response=Mock()
            if url.endswith('inference-servers'):response.json.return_value=next(server_states)
            elif url.endswith('sandbox-token'):response.json.return_value={'token':secrets.token_urlsafe(32)}
            else:response.json.return_value={}
            return response
        jid=str(uuid.uuid4());worker.jobs[jid]={'id':jid,'status':'running'}
        with patch.object(worker,'DATA',data), patch.object(worker.time,'sleep'), patch.object(worker.requests,'get',side_effect=get), patch.object(worker.requests,'delete') as unload, patch.object(worker.requests,'put') as restore, patch('socket.socket') as sock, patch.object(worker.subprocess,'Popen',side_effect=OSError('fixture startup failure')):
            sock.return_value.__enter__.return_value.connect_ex.return_value=1
            worker.run_job(jid)
            unload.assert_called_once();restore.assert_called_once()
        result=json.loads((self.root/'logs'/f'{jid}-result.json').read_text())
        self.assertEqual(result['status'],'failed')
        self.assertTrue(result['local_model_restored'])

    def test_workflow_exports_have_no_credentials(self):
        data=json.loads((Path(worker.__file__).parent/'workflows.json').read_text())
        self.assertEqual(len(data),2)
        for flow in data:
            self.assertFalse(flow['active'])
            for node in flow['nodes']:
                self.assertNotIn('credentials',node)
                if node['type'].endswith('.webhook'):self.assertEqual(node['parameters']['authentication'],'headerAuth')

if __name__=='__main__':unittest.main()
