"""Map local decoder-generation evidence to the Discord review outcome."""
from pathlib import Path
import re

from adaptive.common import canonical, digest, read
import synthetic

MANUAL_TEMPLATES = Path('/etc/laya-decoder/public-templates')
APPROVALS = Path('/var/lib/laya-approvals')


def optional(path):
    try:
        return read(path)
    except FileNotFoundError:
        return None


def version(state):
    # Workers replace records atomically, changing the parent directory mtime.
    # Separate from the production release: completed posts must stay closed.
    stamps = []
    for path in (state/'jobs', APPROVALS/'results', MANUAL_TEMPLATES,
                 Path('/etc/laya-decoder/automatic.json')):
        try:
            stamps.append(path.stat().st_mtime_ns)
        except FileNotFoundError:
            stamps.append(None)
    return digest(canonical(stamps))


def awaiting_adoption(state, job):
    target = job.get('publication')
    if not target or optional(state/'publication-pushed.json') != target:
        return False
    pointer = optional(APPROVALS/'requests/current.json')
    if pointer:
        rid = pointer['id']
        if not re.fullmatch('[a-f0-9]{32}', rid):
            raise ValueError('invalid approval pointer')
        request = read(APPROVALS/'requests'/(rid+'.json'))
        if request['approval'] == target:
            return read(APPROVALS/'results'/(rid+'.json'))['state'] in ('pending', 'applying')
    return True  # Published; verification and the adoption request are next.


def family_code(state, family, records, review_key, created_at, rejected):
    # Family names here originate in the trusted registry or local discovery.
    if not re.fullmatch('[A-Za-z0-9_-]{1,80}', family):
        raise ValueError('invalid generation family')
    filename = family + '.json'
    job = optional(state/'jobs'/filename)
    if job:
        installed = job.get('bundle') and any(r.get('id') == job['bundle'] for r in records)
        stage = job['state']
        if stage == 'submitted' and not job.get('confirmed'):
            return 0
        active = stage in ('submitted', 'awaiting_publication_approval')
        if stage == 'published' and not installed:
            active = awaiting_adoption(state, job)
        if active and not installed:
            owner = job.get('source_review')
            if owner and review_key:
                return 4 if owner != review_key else 0
            # Legacy jobs did not store an owner. A post from a later second
            # provably belongs to a different request origin.
            if created_at and job.get('submitted_at') and created_at > job['submitted_at']:
                return 4
            return 0
    # A replacement decoder may already be queued for the same selector,
    # even though the currently installed decoder rejected this particular input.
    queued = job is not None and job['state'] == 'queued'
    if rejected and not queued:
        return 1
    discovery = optional(state/'discovery'/filename)
    if not discovery:
        return 0  # No authoritative generation decision yet.
    if discovery['state'] == 'known_rejection':
        return 1
    ready_code = 5 if queued and job.get('reason') == 'request_limit' else 0
    # The manual template takes precedence over automatic preparation.
    manual = optional(MANUAL_TEMPLATES/filename)
    if manual is not None:
        if manual.get('family') != family or manual.get('selector') != discovery['selector']:
            raise ValueError('manual template identity mismatch')
        if manual.get('public_synthetic_approved') is True and synthetic.has_independent_examples(manual):
            return ready_code
        return 3
    policy = synthetic.policy()
    if policy:
        recipe = discovery.get('recipe') or synthetic.identify(discovery['selector'])
        if recipe in policy['synthetic_recipes'] or optional(state/'auto-templates'/filename) is not None:
            return ready_code
    return 3


def decision(state, families, records, review_key, created_at, rejected=(), fallback=0):
    if not families:
        return fallback
    codes = {family_code(state, f, records, review_key, created_at, f in rejected) for f in families}
    # Active work outranks a refusal on another possible decoding path.
    return next(code for code in (4, 5, 0, 3, 1) if code in codes)
