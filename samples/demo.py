from concurrent.futures import ThreadPoolExecutor
from tempfile import TemporaryDirectory

from tests.workshop import Workshop, emit_scenario, prepare, sample


def main():
    data = sample()
    with TemporaryDirectory() as directory, Workshop(directory) as site:
        sheet = prepare(site)
        assert sheet['edition_id'] == 'E1'
        site.load('front', 90)
        ordinary = site.ordinary('front', 'F1')['receipt']
        assert ordinary['table_cells'] == [[2, 1], [1, 2]]
        before = site.get('/inspect', order_id='O1')
        assert before['faces']['back']['missing'] == [[0, 0]]
        assert site.post('/deliver', data['delivery'], 409)['error'] == 'incomplete_sheet'
        site.load('back', 0)
        order = site.post('/touchup', data['touchup'])
        gate = site.relay.arm('before', drop_reply=True)
        with ThreadPoolExecutor(max_workers=1) as pool:
            execution = pool.submit(site.touch, 'R1', 202)
            try:
                gate.wait()
                assert len(site.facts()) == 1
                loading = site.load('back', 180)
            finally:
                gate.release.set()
            pending = execution.result(timeout=12)
        assert pending == {'touchup_id': 'T1', 'state': 'pending'}
        first = gate.press_response[1]['receipt']
        assert first['table_cells'] == [[3, 2]] and first['loading_id'] == loading['loading_id']
        site.reopen()
        site.load('back', 90)
        settled = site.touch()
        assert settled['receipt'] == dict(first, paper_cell=[0, 0])
        facts = [receipt for receipt in site.facts() if receipt['kind'] == 'touchup']
        assert facts == [first]
        delivery = site.post('/deliver', data['delivery'])
        site.load('front', 270)
        site.reopen()
        old = site.get('/deliver', delivery_id='D1')
        assert old == delivery
        expected = {'actual_loading': loading['loading_id'], 'table_cells': [[3, 2]], 'count': 1}
        actual = {'actual_loading': facts[0]['loading_id'], 'table_cells': facts[0]['table_cells'], 'count': len(facts)}
        downstream_expected = {'accepted': True, 'back_missing': [], 'impression_id': first['impression_id']}
        downstream = {'accepted': old['inspection']['accepted'],
                      'back_missing': old['inspection']['faces']['back']['missing'],
                      'impression_id': old['inspection']['receipts'][-1]['impression_id']}
        assert actual == expected and downstream == downstream_expected
        emit_scenario('v8', {'edition_id': sheet['edition_id'], 'cell': order['cell'],
                             'issue_turn': 0, 'actual_turn': 180, 'retry_turn': 90},
                      expected, actual, downstream_expected, downstream,
                      ['orders/settlement.py', 'press/impressions.py', 'inspection/faces.py', 'delivery/seal.py'],
                      'The far corner is (3,2); the committed event before reply loss is the reference for delivery.')
        print(f"交件 {old['delivery_id']} · 原纸 {old['paper_id']} · 原补压实录 {first['impression_id']}")


if __name__ == '__main__':
    main()
