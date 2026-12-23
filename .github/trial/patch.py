import re
p="tests/functional/test_fork_features.py"; s=open(p).read()
s=s.replace('''        os.makedirs(os.path.dirname(self.db))
''','''        self.url = "http://127.0.0.1:8090" + self.path
        os.makedirs(os.path.dirname(self.db))
''',1)
s=s.replace('''        self.process = subprocess.Popen(self.command, env=self.env, cwd=ROOT)
''','''        with open("/tmp/ng/conf.d%s.conf" % self.path, "w") as f:
            f.write("""location %s/ { proxy_set_header Host $http_host; proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
              proxy_set_header X-Scheme $scheme; proxy_set_header X-Script-Name "%s"; proxy_pass http://127.0.0.1:%d; }""" % (self.path, self.path, self.port))
        subprocess.run(["nginx", "-c", "/tmp/ng/nginx.conf", "-s", "reload"], check=True)
        self.process = subprocess.Popen(self.command, env=self.env, cwd=ROOT)
''',1)
s=s.replace('''                requests.get(self.url + "/login", headers={"X-Script-Name": self.path}, timeout=5)
''','''                if requests.get(self.url + "/login", timeout=5).status_code != 200: raise requests.ConnectionError
''',1)
s=s.replace('''        self.headers["X-Script-Name"] = server.path         # as nginx sends it
''','',1)
open(p,"w").write(s)
