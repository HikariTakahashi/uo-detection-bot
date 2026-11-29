#!/usr/bin/env python3
"""Bounded Pi Luna worker. Only operator-approved synthetic examples leave Pi."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import sys
import urllib.request
import uuid
import time
ROOT=Path(__file__).resolve().parents[2]
sys.path[:0]=[str(ROOT/'experiments/laya/luna_decoder'),str(ROOT/'experiments/laya')]
from adaptive.common import read,atomic,canonical,digest
from adaptive.discovery import blind_prompt,validate_selector
from adaptive.registry import Registry
from pipeline import verify_reply
import synthetic
import estimation

ORIGIN='https://luna-direct-api.hikarit0407.workers.dev'
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args):raise ValueError('relay redirect forbidden')

def call(path,method='GET',value=None):
    key=(Path(os.environ['CREDENTIALS_DIRECTORY'])/'luna-key').read_text().strip()
    request=urllib.request.Request(ORIGIN+path, None if value is None else json.dumps(value).encode(),
        {'Authorization':'Bearer '+key,'Content-Type':'application/json','Accept':'application/json','User-Agent':'uo-decoder-pi/1.0'},method=method)
    with urllib.request.build_opener(NoRedirect).open(request,timeout=25) as response:
        raw=response.read(131073)
        if len(raw)>131072:raise ValueError('relay response bound')
        return json.loads(raw)


def advance(state,templates,image,transport=call,automatic=None,now=None):
    state=Path(state);templates=Path(templates);state.mkdir(parents=True,exist_ok=True)
    with (state/'generation.lock').open('a') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        jobs=state/'jobs';jobs.mkdir(exist_ok=True)
        now=int(time.time()) if now is None else now
        generated=synthetic.prepare(state,automatic['synthetic_recipes']) if automatic else None
        attempted=estimation.attempted(state,now,daily=bool(automatic))
        # Default lifetime budget three. A new explicitly reviewed batch is needed
        # for more; restarts and retries do not reset this limit.
        for discovery in sorted((state/'discovery').glob('*.json')):
            item=read(discovery)
            if item['state']=='known_rejection':continue
            family=item['family'];template=templates/(family+'.json')
            if not template.exists() and generated:template=generated/(family+'.json')
            if not template.exists():continue
            t=read(template)
            fields={'family','selector','samples','cases','public_synthetic_approved'}
            if 'specification' in t:fields.add('specification')
            if set(t)!=fields or t['family']!=family or t['selector']!=item['selector'] or t['public_synthetic_approved'] is not True:raise ValueError('approved public synthetic template required')
            prompt=synthetic.prompt(t) if 'specification' in t else blind_prompt(t['samples'])
            validate_selector(t['selector'])
            if family!='discovered-'+digest(canonical(t['selector']))[:16]:raise ValueError('family selector mismatch')
            if not synthetic.has_independent_examples(t):
                raise ValueError('valid shared samples and independent positive/rejection cases required')
            cases=t['cases']
            path=jobs/(family+'.json');sha=digest(canonical(t))
            job=read(path) if path.exists() else {'request_id':'luna-'+str(uuid.uuid4()),'state':'queued','template_sha256':sha}
            if job['state'] == 'queued' and not job.get('source_review') and item.get('source_review'):
                job['source_review'] = item['source_review']
            if job['template_sha256']!=sha:raise ValueError('submitted template changed')
            if job['state'] not in ('queued','submitted'):continue
            if job['state']=='queued':
                if attempted >= (automatic['daily_jobs'] if automatic else 3):
                    if job.get('reason') != 'request_limit':
                        job['reason'] = 'request_limit'
                        atomic(path, job)
                    continue
                if job.pop('reason', None) is not None:
                    atomic(path, job)
                if not transport('/v1/connection').get('send_enabled'):return
                job.update(state='submitted',prompt_sha256=digest(prompt),submitted_at=now);atomic(path,job);attempted+=1
                try:transport('/v1/jobs','POST',{'request_id':job['request_id'],'prompt':prompt,'share_approved':True})
                except Exception:continue # Only GET on all subsequent invocations.
            try:reply=transport('/v1/jobs/'+job['request_id'])
            except Exception:continue
            if reply.get('status') in ('ERROR','TIMEOUT'):
                job['state']=reply['status'].lower();atomic(path,job);continue
            if reply.get('request_id', job['request_id']) != job['request_id']:
                raise ValueError('relay job identity mismatch')
            if reply.get('status') in ('PENDING', 'QUEUED', 'SENT', 'RUNNING') and not job.get('confirmed'):
                # submitted is saved before POST. Only a reply from the relay
                # proves there is a request for other posts to share.
                job['confirmed'] = True
                atomic(path, job)
            if reply.get('status')!='REPLIED':continue
            verify_reply(reply,job['request_id'])
            atomic(state/'replies'/(job['request_id']+'.json'),reply)
            registry=Registry(state/'proposals'/family/'registry',image)
            try:bundle=registry.stage(family,reply,cases,selector=t['selector'])
            except Exception:
                job['state']='validation_failed';atomic(path,job);continue
            contract={'schema':1,'scope':'synthetic-evaluation-only','family':family,'selector':t['selector'],'cases':cases}
            contract_path=state/'proposals'/family/'contract.json';atomic(contract_path,contract)
            job.update(state='awaiting_publication_approval',bundle=bundle,contract_sha256=digest(contract_path.read_bytes()))
            atomic(path,job)

        estimation.advance(state,image,transport,estimation.policy(),now=now,
                           limit=automatic['daily_jobs'] if automatic else 3,daily=bool(automatic),generation_locked=True)


def main():
    p=argparse.ArgumentParser();p.add_argument('--state',type=Path,required=True);p.add_argument('--templates',type=Path,required=True);p.add_argument('--image',required=True);a=p.parse_args()
    try:advance(a.state,a.templates,a.image,automatic=synthetic.policy())
    except Exception:print('Generation deferred; inspect local job states (no automatic resubmission).',file=sys.stderr);raise SystemExit(1)

if __name__=='__main__':main()
