import sys,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import legacy_client
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'native'))
import repovault_bridge as b
import h11

HOST='private-test.cloudpub.ru'
def request(method=b'GET',headers=None,target=b'/'):
    return h11.Request(method=method,target=target,headers=headers or [(b'host',HOST.encode())])

class BridgePolicy(unittest.TestCase):
    def test_fixed_upstream_and_untrusted_forwarded_headers_removed(self):
        h=b.request_headers(request(headers=[(b'host',HOST.encode()),(b'x-forwarded-for',b'127.0.0.1'),(b'x-forwarded-host',b'evil'),(b'forwarded',b'host=evil'),(b'authorization',b'Basic secret')]),HOST)
        self.assertIn((b'host',b'localhost:8443'),h)
        self.assertFalse(any(k.startswith(b'x-forwarded') or k in (b'forwarded',b'authorization')for k,v in h))
    def test_wrong_host_and_unknown_published_host_denied(self):
        for host in ('evil.cloudpub.ru','localhost:8443','127.0.0.1'):
            with self.assertRaises(b.Rejected):b.request_headers(request(headers=[(b'host',host.encode())]),HOST)
        with self.assertRaises(b.Rejected):b.request_headers(request(),None)
    def test_origin_required_and_cross_site_denied_before_rewrite(self):
        for origin in (None,b'https://evil.example',b'https://localhost:8443',b'null'):
            h=[(b'host',HOST.encode())]
            if origin:h.append((b'origin',origin))
            with self.assertRaises(b.Rejected):b.request_headers(request(b'POST',h),HOST)
        h=b.request_headers(request(b'POST',[(b'host',HOST.encode()),(b'origin',('https://'+HOST).encode())]),HOST)
        self.assertIn((b'origin',b'https://localhost:8443'),h)
    def test_connect_absolute_urls_and_network_paths_denied(self):
        for r in [request(b'CONNECT'),request(target=b'https://evil.example/'),request(target=b'//evil.example/'),request(target=b'/foo\\bar')]:
            with self.assertRaises(b.Rejected):b.request_headers(r,HOST)
    def test_chunked_expect_and_large_body_denied(self):
        for k,v in [(b'transfer-encoding',b'chunked'),(b'expect',b'100-continue'),(b'content-length',b'16385')]:
            with self.assertRaises(b.Rejected):b.request_headers(request(b'POST',[(b'host',HOST.encode()),(b'origin',('https://'+HOST).encode()),(k,v)]),HOST)
    def test_secure_cookies_preserved_and_upstream_redirect_rewritten(self):
        h=b.response_headers([(b'set-cookie',b'rv_admin=sentinel; Secure; HttpOnly; SameSite=Strict'),(b'location',b'https://localhost:8443/login')],HOST)
        self.assertIn((b'location',('https://'+HOST+'/login').encode()),h)
        self.assertIn((b'set-cookie',b'rv_admin=sentinel; Secure; HttpOnly; SameSite=Strict'),h)
        for location in (b'http://evil.example/',b'//evil.example/',b'https://evil.example/'):
            with self.assertRaises(b.Rejected):b.response_headers([(b'location',location)],HOST)
    def test_only_recorded_origin_certificate_trusted(self):
        bridge=b.RepoVaultBridge(Path(__file__).resolve().parents[1]/'native/repovault-cert.pem')
        import ssl
        self.assertTrue(bridge.context.check_hostname)
        self.assertEqual(bridge.context.verify_mode,ssl.CERT_REQUIRED)
        self.assertGreaterEqual(bridge.context.minimum_version,ssl.TLSVersion.TLSv1_2)

if __name__=='__main__':unittest.main(verbosity=2)
