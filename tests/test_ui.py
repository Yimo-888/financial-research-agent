"""UI routing tests: Redis, Celery and the model are faked, no socket is opened."""
from finagent import evidence, jobs, report, ui
from finagent.agent import AgentResult

RUN = 'a' * 32


def test_home_page_has_both_forms():
    status, page = ui.respond('GET', '/', {})
    assert status == 200 and 'action="/ask"' in page and 'action="/report"' in page


def test_ask_queues_the_question_and_returns_a_waiting_page(monkeypatch):
    queued = []
    monkeypatch.setattr(jobs, 'submit', lambda q: queued.append(q) or RUN)
    status, page = ui.respond('POST', '/ask', {'question': '  Apple revenue?  '})
    assert status == 202 and queued == ['Apple revenue?']
    assert f'url=/runs/{RUN}' in page and 'refresh' in page


def test_ask_must_be_a_post_so_a_link_cannot_spend_the_api_key(monkeypatch):
    monkeypatch.setattr(jobs, 'submit', lambda q: 1 / 0)
    assert ui.respond('GET', '/ask', {'question': 'Apple revenue?'})[0] == 404


def test_empty_question_is_not_queued(monkeypatch):
    monkeypatch.setattr(jobs, 'submit', lambda q: 1 / 0)
    assert ui.respond('POST', '/ask', {'question': '   '})[0] == 404


def test_queue_failure_is_shown_not_raised(monkeypatch):
    def down(question):
        raise ConnectionError('redis is down')
    monkeypatch.setattr(jobs, 'submit', down)
    status, page = ui.respond('POST', '/ask', {'question': 'Apple revenue?'})
    assert status == 500 and 'ConnectionError: redis is down' in page


def test_queued_run_keeps_the_page_refreshing(monkeypatch):
    monkeypatch.setattr(jobs, 'status', lambda run_id: {'status': 'running'})
    status, page = ui.respond('GET', f'/runs/{RUN}', {})
    assert status == 202 and 'refresh' in page and 'being researched' in page


def test_finished_run_shows_its_evidence(monkeypatch):
    ev = evidence.build('Apple revenue?', AgentResult(answer='No data.'))
    monkeypatch.setattr(jobs, 'status', lambda run_id: {'status': 'done', 'evidence': ev})
    status, page = ui.respond('GET', f'/runs/{RUN}', {})
    assert status == 200 and '<h1>Apple revenue?</h1>' in page and 'No data.' in page
    assert 'refresh' not in page


def test_failed_run_shows_its_error(monkeypatch):
    monkeypatch.setattr(jobs, 'status',
                        lambda run_id: {'status': 'failed', 'error': 'RuntimeError: no API key'})
    status, page = ui.respond('GET', f'/runs/{RUN}', {})
    assert status == 500 and 'RuntimeError: no API key' in page


def test_unknown_run_is_404(monkeypatch):
    monkeypatch.setattr(jobs, 'status', lambda run_id: None)
    assert ui.respond('GET', f'/runs/{RUN}', {})[0] == 404


def test_run_id_must_look_like_a_run_id(monkeypatch):
    monkeypatch.setattr(jobs, 'status', lambda run_id: 1 / 0)
    assert ui.respond('GET', '/runs/../../etc', {})[0] == 404


def test_report_page_links_sources_and_shows_expressions(monkeypatch):
    built = []
    cell = {'value': 1_000_000_000, 'unit': 'USD', 'period_start': '2023-01-01',
            'period_end': '2023-12-31', 'source': 'https://www.sec.gov/f/'}
    rep = {'year': 2023,
           'columns': [{'key': 'revenue', 'label': 'Revenue'}, {'key': 'net_margin', 'label': 'Net margin'},
                       {'key': 'gross_margin', 'label': 'Gross margin'}],
           'rows': [{'ticker': 'AAA', 'company': 'Alpha', 'period_end': '2023-12-31', 'cells': {
                        'revenue': cell,
                        'net_margin': {'value': 20.0, 'unit': '%', 'expression': '2 / 10 * 100'},
                        'gross_margin': {'error': 'no gross_profit reported for fiscal 2023'}}},
                    {'ticker': 'ZZZ', 'error': 'unknown ticker: ZZZ'}]}
    monkeypatch.setattr(report, 'build', lambda tickers, year: built.append((tickers, year)) or rep)
    status, page = ui.respond('GET', '/report', {'tickers': 'aaa, zzz', 'year': '2023'})
    assert status == 200 and built == [(['aaa', 'zzz'], 2023)]
    assert '<a href="https://www.sec.gov/f/" title="2023-01-01 → 2023-12-31">$1.00B</a>' in page
    assert 'title="2 / 10 * 100 = 20.0000">20.0%</td>' in page
    assert 'title="no gross_profit reported for fiscal 2023">n/a</td>' in page
    assert 'unknown ticker: ZZZ' in page


def test_report_with_a_bad_year_is_an_error_page():
    status, page = ui.respond('GET', '/report', {'tickers': 'AAA', 'year': 'soon'})
    assert status == 500 and 'ValueError' in page


def test_unknown_path_is_404():
    assert ui.respond('GET', '/admin', {})[0] == 404
