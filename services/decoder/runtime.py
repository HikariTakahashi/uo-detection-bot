#!/usr/bin/env python3
"""Pi-only restoration service. Message/user IDs, Discord secrets and counts stay in Go.
Only local channel scope is passed for the opt-in estimation export policy."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'experiments/laya/luna_decoder'),str(ROOT/'experiments/laya')]
from adaptive.common import atomic, canonical, digest, read
from adaptive.discovery import candidate, dispatch
from adaptive.engine import explore
from adaptive.registry import Registry
import synthetic
import generation_review
import estimation


def inference(route, value):
    request=urllib.request.Request('http://127.0.0.1:8766/adaptive/'+route,
        json.dumps(value,ensure_ascii=False).encode(),{'Content-Type':'application/json'})
    with urllib.request.urlopen(request,timeout=45) as response:
        raw=response.read(65537)
        if len(raw)>65536:raise ValueError('inference response bounds')
        return json.loads(raw)


class Runtime:
    def __init__(self,state,image,predict=inference,execute=None,fixed=None):
        self.state=Path(state);self.image=image;self.predict=predict;self.execute=execute
        self.fixed=fixed or self.fixed_view
        self.helper=ROOT/'discord-bot-linux-arm64'
        self.policy=digest(canonical([digest(p.read_bytes()) for p in (
            ROOT/'experiments/laya/production_policy.py', Path(__file__),
            ROOT/'services/decoder/synthetic.py', ROOT/'services/decoder/generation_review.py',
            ROOT/'services/decoder/estimation.py',
            ROOT/'experiments/laya/luna_decoder/adaptive/estimation_reply.py',
            ROOT/'experiments/laya/luna_decoder/adaptive/engine.py',
            *([self.helper] if fixed is None else []))]))

    def fixed_view(self,text,words):
        raw=subprocess.run([str(self.helper),'-restore-view'],
            input=json.dumps({'text':text,'words':words},ensure_ascii=False).encode(),
            stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=3,check=True,
            env={'LANG':'C.UTF-8'}).stdout
        if len(raw)>262144:raise ValueError('fixed view bounds')
        value=json.loads(raw)
        if set(value)!={'candidates','literal_units'} or type(value['literal_units']) is not int or not 0<=value['literal_units']<=2000:raise ValueError('fixed view contract')
        if not isinstance(value['candidates'],list) or len(value['candidates'])>32 or any(not isinstance(v,str) or not 0<len(v)<=2000 for v in value['candidates']):raise ValueError('fixed candidates bounds')
        return value

    def snapshot(self):
        snapshot=self.state.resolve(strict=True)
        registry=Registry(snapshot/'installed',self.image)
        approval=read(snapshot/'active-production.json')
        if approval['registry_revision']!=registry.revision():raise ValueError('unapproved registry')
        return digest(canonical([approval['commit'],approval['index_sha256'],registry.revision(),self.policy])),registry

    def release(self):
        return self.snapshot()[0]

    def estimate(self,value):
        if set(value)-{'text','revision','channel_id','start','end'} or not {'text','revision','channel_id'}<=set(value):
            raise ValueError('explicit estimation fields')
        status=estimation.Queue(self.state.parent).enqueue(value['text'],value['revision'],self.release(),
            channel_id=value['channel_id'],explicit=True,start=value.get('start'),end=value.get('end'))
        return self.estimate_status(status['id'])

    def estimate_status(self,request_id):
        return estimation.Queue(self.state.parent).refresh_policy(request_id,estimation.policy())

    def queue_unknown(self,text,value,release):
        if not value.get('channel_id') or not estimation.indicators(text):return None
        status=estimation.Queue(self.state.parent).enqueue(text,value['revision'],release,channel_id=value['channel_id'],derived=text!=value['text'])
        return self.estimate_status(status['id']) if status else None

    def prepare_candidates(self,text,registry,release,source_review=None):
        inference=synthetic.infer_chain(text)
        records=registry.active();pending=[]
        for plan in inference['plans']:
            matches=[r for r in records if r.get('family')==plan['family'] or r.get('selector')==plan['selector']]
            # A historical hex decoder cannot prove the new competing-candidate contract.
            covered=bool(matches)
            if covered and plan['recipe']=='hex-or-x9':
                covered=any(read(registry.path/'bundles'/r['id']/'verification.json')['cases']==synthetic.build('hex-or-x9')['cases'] for r in matches)
            if covered:continue
            pending.append(plan['family'])
            path=self.state.parent/'discovery'/(plan['family']+'.json')
            value={**plan,'state':'awaiting_public_samples','release':release}
            previous=read(path) if path.exists() else None
            owner = source_review
            if previous and previous['state'] != 'known_rejection':
                owner = previous.get('source_review') or source_review
            if owner:
                value['source_review'] = owner
            if previous!=value:atomic(path,value)
        return sorted(set(pending)),inference['state']

    def analyze(self,value):
        source_review = value.get('review_key')
        if source_review is not None and (not isinstance(source_review,str) or not re.fullmatch('[a-f0-9]{64}',source_review)):
            raise ValueError('invalid local review key')
        created_at = value.get('review_created', 0)
        if type(created_at) is not int or created_at < 0:
            raise ValueError('invalid local review timestamp')
        if set(value)-{'text','revision','words','channel_id','review_key','review_created'} or not {'text','revision','words'}<=set(value):raise ValueError('invalid fields')
        if 'channel_id' in value and (not isinstance(value['channel_id'],str) or not re.fullmatch('[0-9]{17,20}',value['channel_id'])):raise ValueError('invalid channel')
        text,revision,words=value['text'],value['revision'],value['words']
        if not isinstance(text,str) or not 1<=len(text)<=2000 or not re.fullmatch('[a-f0-9]{64}',revision):raise ValueError('input bounds')
        if not isinstance(words,list) or not 1<=len(words)<=1024 or any(not isinstance(w,str) or not 1<=len(w)<=80 for w in words):raise ValueError('word bounds')
        release,registry=self.snapshot();records=registry.active()
        # Always try installed decoders FIRST. A model context limit cannot block
        # a deterministic restoration already available in the approved registry.
        kwargs={} if self.execute is None else {'execute':self.execute}
        result={'revision':revision,'release':release,'unknown':False,'label':'uncertain','units':0,'families':[]}
        def unknown(families=(), *, rejected=(), fallback=0, estimate_text=None):
            result['unknown'] = True
            result['families'] = sorted(set(families))
            if estimate_text is not None:
                status = self.queue_unknown(estimate_text, value, release)
                if status:
                    result['estimation'] = status
                    return result
            result['review_code'] = generation_review.decision(
                self.state.parent, result['families'], records, source_review, created_at, rejected, fallback)
            return result

        views={}
        def view(body):
            if body not in views:
                v=self.fixed(body,words)
                # Competing public interpretations must not be rescued by a
                # word hit or by one decoder rejecting a competing candidate.
                v={**v,'blocked':not v['literal_units'] and synthetic.infer_chain(body)['state']=='ambiguous_candidates'}
                views[body]=v
            return views[body]
        graph=explore(text,records,self.image,view=view,**kwargs)
        if graph['status']!='terminal':
            families = []
            candidates = graph.get('candidates', [])
            for body in candidates:
                pending,_ = self.prepare_candidates(body,registry,release,source_review)
                families.extend(pending)
            errors = graph.get('errors', [])
            rejected = set()
            if errors and all(e.get('error') == 'no_decoder_accepted' for e in errors):
                rejected = {f for e in errors for f in e.get('families', [])} - set(families)
                families.extend(rejected)
            # A timeout, execution error, cycle or exhausted search cannot prove
            # that there are no candidates. Keep those existing technical holds.
            fallback = 0
            if graph['status'] == 'ambiguous' and not families and not any(
                    synthetic.explicit_candidate(t) or candidate(t) for t in [text, *candidates]):
                fallback = 2
            return unknown(families, rejected=rejected, fallback=fallback, estimate_text=text)
        body=graph['text']
        if any(ord(c)<32 and c not in '\r\n\t' for c in body):
            return unknown(fallback=2)
        fixed=view(body)
        if fixed['blocked']:return unknown()
        if fixed['literal_units']:
            return {**result,'label':'mockery','units':fixed['literal_units']}
        pending,inference_state=self.prepare_candidates(body,registry,release,source_review)
        if pending or inference_state=='ambiguous_candidates':return unknown(pending)
        status=self.queue_unknown(body,value,release)
        if status:return {**result,'unknown':True,'estimation':status}
        detection=self.predict('detect',{'text':body,'words':words})
        c=synthetic.explicit_candidate(body) or candidate(body,detection['suspected'])
        # A model suspicion or technical hold alone is not format evidence.
        # Without a concrete candidate, use the target-aware ordinary judgment.
        rejected = set(graph.get('rejected_families', []))
        if c:
            matched = any(r.get('selector') == c['selector'] and dispatch(r, body) is not None
                          for r in records)
            if matched:
                rejected.add(c['family'])
            # Never send a real message or its reversible encoding to Luna.
            # The local discovery record links a format to its first review.
            # The relay only receives the approved synthetic template.
            path=self.state.parent/'discovery'/(c['family']+'.json')
            discovery = generation_review.optional(path)
            if discovery is None:
                discovery = {'family':c['family'],'selector':c['selector'],
                             'state':'known_rejection' if matched else 'awaiting_public_samples',
                             'release':release}
                if source_review:
                    discovery['source_review'] = source_review
                atomic(path, discovery)
            elif source_review and not discovery.get('source_review'):
                atomic(path, {**discovery, 'source_review':source_review})
            return unknown(rejected | {c['family']}, rejected=rejected)
        if rejected:
            return unknown(rejected, rejected=rejected)
        judgment=self.predict('judge',{'text':body,'words':words})
        if judgment.get('label') not in ('mockery','other','uncertain') or type(judgment.get('units')) is not int or not 0<=judgment['units']<=2000:raise ValueError('invalid judgment')
        if judgment['label']!='mockery' and judgment['units']!=0:raise ValueError('invalid units')
        return {**result,**judgment}


class Server(ThreadingHTTPServer):
    daemon_threads=True
    request_queue_size=4
    def __init__(self,address,runtime):
        if address[0]!='127.0.0.1':raise ValueError('loopback only')
        self.runtime=runtime;self.lock=threading.Lock();self.connections=threading.BoundedSemaphore(4)
        super().__init__(address,Handler)
    def process_request(self,request,address):
        if not self.connections.acquire(False):request.close();return
        try:super().process_request(request,address)
        except BaseException:self.connections.release();raise
    def process_request_thread(self,request,address):
        try:super().process_request_thread(request,address)
        finally:self.connections.release()
    def handle_error(self,*args):pass


class Handler(BaseHTTPRequestHandler):
    def setup(self):super().setup();self.request.settimeout(5)
    def log_message(self,*args):pass
    def respond(self,status,value):
        raw=json.dumps(value,ensure_ascii=False).encode()
        self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
    def do_GET(self):
        if self.path.startswith('/estimates/'):
            try:self.respond(200,self.server.runtime.estimate_status(self.path[len('/estimates/'):]))
            except (ValueError,FileNotFoundError):self.respond(404,{})
            return
        if self.path!='/health':self.respond(404,{});return
        try:self.respond(200,{'status':'ready','release':self.server.runtime.release(),
                              'generation':generation_review.version(self.server.runtime.state.parent)})
        except Exception:self.respond(503,{'status':'not_ready'})
    def do_POST(self):
        if self.path not in ('/analyze','/estimate'):self.respond(404,{});return
        if not self.server.lock.acquire(False):self.respond(503,{'error':'busy'});return
        try:
            lengths=self.headers.get_all('Content-Length',[])
            if self.headers.get('Transfer-Encoding') or self.headers.get('Content-Type')!='application/json' or len(lengths)!=1:raise ValueError()
            length=int(lengths[0])
            if not 0<length<=32768:raise ValueError()
            raw=self.rfile.read(length)
            if len(raw)!=length:raise ValueError()
            action=self.server.runtime.analyze if self.path=='/analyze' else self.server.runtime.estimate
            self.respond(200,action(json.loads(raw)))
        except ValueError:self.respond(400,{'error':'invalid_request_or_result'})
        except Exception:self.respond(503,{'error':'temporarily_unavailable'})
        finally:self.server.lock.release()


def main():
    p=argparse.ArgumentParser();p.add_argument('--state',type=Path,required=True);p.add_argument('--image',required=True);a=p.parse_args()
    with Server(('127.0.0.1',8767),Runtime(a.state,a.image)) as server:server.serve_forever()

if __name__=='__main__':main()
