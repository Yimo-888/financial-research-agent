"""
Background questions. The web page queues one Celery task per question and
answers at once, so a slow agent run never holds up other visitors.

Redis is both the queue (Celery's broker) and the store for results, keyed by
run id, so an evidence page can be opened again after it finished.

    redis-server
    celery -A finagent.jobs worker --concurrency=4

--concurrency is how many agent runs, and so Claude calls, run at once.
"""
import json
import os
import uuid

import redis
from celery import Celery
from celery.signals import worker_process_init
from dotenv import load_dotenv

from . import agent, evidence

BROKER = os.environ.get('REDIS_URL', 'redis://localhost:6379/0')
RUN_TTL = 7 * 24 * 3600            # finished runs are kept for a week

app = Celery('finagent', broker=BROKER)


@worker_process_init.connect
def _read_env(**_):
    # Each worker process reads .env itself, as the web server does, for the API key.
    load_dotenv()


def _redis():
    # A new client per call: a client holds sockets, and forked workers must not share one.
    return redis.Redis.from_url(BROKER)


def _key(run_id):
    return f'finagent:run:{run_id}'


def _save(run_id, record):
    _redis().set(_key(run_id), json.dumps(record, default=str), ex=RUN_TTL)


def status(run_id):
    """{'status': queued|running|done|failed, ...}, or None for an unknown run."""
    raw = _redis().get(_key(run_id))
    return json.loads(raw) if raw else None


def submit(question):
    """Queue a question and return its run id. The run is saved as queued
    first, so the page can show it even before a worker picks it up."""
    run_id = uuid.uuid4().hex
    _save(run_id, {'status': 'queued'})
    ask.delay(run_id, question)
    return run_id


# No automatic retry: a retry would run the whole agent again and pay for
# every Claude call a second time. Tools already return errors instead of raising.
@app.task(name='finagent.ask', soft_time_limit=540, time_limit=600)
def ask(run_id, question):
    _save(run_id, {'status': 'running'})
    try:
        result = agent.run(question)
        _save(run_id, {'status': 'done', 'evidence': evidence.build(question, result)})
    except Exception as exc:
        _save(run_id, {'status': 'failed', 'error': f'{type(exc).__name__}: {exc}'})
