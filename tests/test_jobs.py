"""Background runs: Redis and Celery are faked, the agent is scripted."""
import pytest

from finagent import agent, jobs
from finagent.agent import AgentResult


class FakeRedis:
    def __init__(self):
        self.data, self.ttl = {}, {}

    def set(self, key, value, ex=None):
        self.data[key] = value
        self.ttl[key] = ex

    def get(self, key):
        return self.data.get(key)


@pytest.fixture
def redis_(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(jobs, '_redis', lambda: fake)
    return fake


@pytest.fixture
def queued(monkeypatch):
    """Records what would have been sent to the Celery queue."""
    sent = []
    monkeypatch.setattr(jobs.ask, 'delay', lambda *args: sent.append(args))
    return sent


def test_submit_returns_a_run_id(redis_, queued):
    run_id = jobs.submit('Apple revenue?')
    assert len(run_id) == 32 and int(run_id, 16) >= 0


def test_submit_marks_the_run_queued_before_sending_the_task(redis_, queued, monkeypatch):
    seen = []
    monkeypatch.setattr(jobs.ask, 'delay',
                        lambda *args: (seen.append(jobs.status(args[0])), queued.append(args)))
    run_id = jobs.submit('Apple revenue?')
    assert seen == [{'status': 'queued'}]    # visible before the worker can start it
    assert queued == [(run_id, 'Apple revenue?')]


def test_finished_run_keeps_its_evidence_for_a_week(redis_, monkeypatch):
    monkeypatch.setattr(agent, 'run', lambda q: AgentResult(answer='No data.'))
    jobs.ask('abc', 'Apple revenue?')
    assert jobs.status('abc')['evidence']['answer'] == 'No data.'
    assert redis_.ttl[jobs._key('abc')] == jobs.RUN_TTL


def test_worker_marks_the_run_running_while_the_agent_works(redis_, monkeypatch):
    seen = []

    def agent_run(question):
        seen.append(jobs.status('abc')['status'])
        return AgentResult(answer='No data.')
    monkeypatch.setattr(agent, 'run', agent_run)
    jobs.ask('abc', 'Apple revenue?')
    assert seen == ['running']


def test_agent_failure_is_recorded_not_raised(redis_, monkeypatch):
    def boom(question):
        raise RuntimeError('no API key')
    monkeypatch.setattr(agent, 'run', boom)
    jobs.ask('abc', 'Apple revenue?')
    assert jobs.status('abc') == {'status': 'failed', 'error': 'RuntimeError: no API key'}


def test_failed_run_is_not_retried(redis_, monkeypatch):
    calls = []

    def boom(question):
        calls.append(question)
        raise RuntimeError('timeout')
    monkeypatch.setattr(agent, 'run', boom)
    jobs.ask('abc', 'Apple revenue?')
    assert calls == ['Apple revenue?']       # a retry would pay for every Claude call again


def test_unknown_run_has_no_status(redis_):
    assert jobs.status('0' * 32) is None
