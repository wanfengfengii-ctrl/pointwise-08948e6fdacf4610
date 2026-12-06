from concurrent.futures import ThreadPoolExecutor

from tests.workshop import WorkshopTestCase, emit_scenario, ready_for_touchup, sample


class TouchupTests(WorkshopTestCase):
    def test_normal_touchup(self):
        obligation = ready_for_touchup(self.site)
        self.assertEqual(obligation, dict(sample()['touchup'], paper_id='P1'))
        loading = self.site.get('/load')['loading']
        self.assertEqual(self.site.get('/status', touchup_id='T1'), {'touchup_id': 'T1', 'state': 'unstarted'})
        first = self.site.touch()['receipt']
        self.assertEqual(first['loading_id'], loading['loading_id'])
        self.assertEqual(first['table_cells'], [[0, 0]])
        self.assertEqual(first['paper_cell'], [0, 0])
        delivered = self.site.post('/deliver', sample()['delivery'])
        self.assertTrue(delivered['inspection']['accepted'])
        back = delivered['inspection']['faces']['back']
        self.assertEqual(back['missing'], [])
        self.assertEqual(back['origins'], [{'cell': [0, 0], 'impression_ids': [first['impression_id']]}])
        self.assertEqual(delivered['inspection']['receipts'][-1], self.touch_facts()[0])

    def test_same_order_after_settlement_and_conflict(self):
        original = ready_for_touchup(self.site)
        settled = self.site.touch()
        self.assertEqual(self.site.post('/touchup', sample()['touchup']), original)
        changed = dict(sample()['touchup'], cell=[1, 0])
        self.assertEqual(self.site.post('/touchup', changed, 409), {'error': 'touchup_id_conflict'})
        self.assertEqual(self.site.post('/touchup', dict(changed, touchup_id='T2'), 409),
                         {'error': 'no_open_defect'})
        self.assertEqual(self.site.post('/touchup', dict(sample()['touchup'], touchup_id='T3'), 409),
                         {'error': 'no_open_defect'})
        self.assertEqual(self.site.touch('OTHER-REQUEST'), settled)
        self.assertEqual(self.site.get('/status', touchup_id='T1'), settled)
        self.assertEqual(self.site.get('/status', 404, touchup_id='T2'), {'error': 'unknown_touchup'})
        self.assertEqual(len(self.touch_facts()), 1)

    def test_wrong_face_then_reload(self):
        ready_for_touchup(self.site)
        self.site.load('front', 180)
        self.assertEqual(self.site.touch(expected=409), {'state': 'rejected', 'reason': 'wrong_face'})
        self.assertEqual(self.touch_facts(), [], 'v6_wrong_face_strikes')
        self.assertEqual(self.site.get('/status', touchup_id='T1'), {'touchup_id': 'T1', 'state': 'unstarted'})
        correct = self.site.load('back', 270)
        first = self.site.touch()
        self.assertEqual(first['receipt']['loading_id'], correct['loading_id'])
        self.assertEqual(first['receipt']['table_cells'], [[0, 3]])
        self.assertEqual(self.site.touch(), first)
        self.assertEqual(len(self.touch_facts()), 1)

    def test_rotation_after_issue(self):
        ready_for_touchup(self.site)
        gate = self.site.relay.arm('before')
        with ThreadPoolExecutor(max_workers=1) as pool:
            execution = pool.submit(self.site.touch)
            try:
                gate.wait()
                self.assertEqual(self.touch_facts(), [])
                actual_loading = self.site.load('back', 180)
            finally:
                gate.release.set()
            result = execution.result(timeout=12)
        facts = self.touch_facts()
        expected = {'count': 1, 'table_cells': [[3, 2]], 'loading_id': actual_loading['loading_id']}
        self.assertEqual(len(facts), expected['count'], 'v7_touchup_strike_count')
        actual = {'count': len(facts), 'table_cells': facts[0]['table_cells'], 'loading_id': facts[0]['loading_id']}
        self.assertEqual(actual, expected, 'v7_actual_table_point')
        self.assertEqual(result['receipt']['paper_cell'], [0, 0])
        report = self.site.get('/inspect', order_id='O1')
        downstream_expected = {'covered': [[0, 0]], 'missing': [], 'accepted': True}
        downstream = {key: report['faces']['back'][key] for key in ('covered', 'missing')}
        downstream['accepted'] = report['accepted']
        self.assertEqual(downstream, downstream_expected, 'v7_back_coverage')
        emit_scenario('v7', {'width': 4, 'height': 3, 'face': 'back', 'cell': [0, 0],
                              'issue_turn': 0, 'actual_turn': 180}, expected, actual,
                      downstream_expected, downstream,
                      ['orders/touchup.py', 'orders/settlement.py', 'press/impressions.py', 'inspection/faces.py'],
                      'Hand calculation: the far corner of a four-by-three grid is (3,2).')

    def test_late_attempt_after_retry(self):
        ready_for_touchup(self.site)
        gate = self.site.relay.arm('before')
        with ThreadPoolExecutor(max_workers=1) as pool:
            original = pool.submit(self.site.touch)
            try:
                gate.wait()
                self.site.load('back', 180)
                first = self.site.touch()
                self.site.load('front', 0)
            finally:
                gate.release.set()
            self.assertEqual(original.result(timeout=12), first)
        self.assertEqual(len(self.touch_facts()), 1)
        self.assertEqual(self.touch_facts()[0]['table_cells'], [[3, 2]])
