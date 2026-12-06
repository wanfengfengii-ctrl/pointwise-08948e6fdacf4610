from concurrent.futures import ThreadPoolExecutor

from tests.workshop import WorkshopTestCase, emit_scenario, prepare, ready_for_touchup, sample


class DeliveryTests(WorkshopTestCase):
    def test_missing_face_rejects_delivery(self):
        prepare(self.site)
        self.site.load('front', 90)
        self.site.ordinary('front', 'F1')
        report = self.site.get('/inspect', order_id='O1')
        self.assertEqual(report['faces']['front']['missing'], [])
        self.assertEqual(report['faces']['back']['missing'], [[0, 0]])
        self.assertFalse(report['accepted'])
        self.assertEqual(self.site.post('/deliver', sample()['delivery'], 409), {'error': 'incomplete_sheet'})
        self.assertEqual(self.site.get('/deliver', 404, delivery_id='D1'), {'error': 'unknown_delivery'})
        self.site.load('back', 180)
        self.site.ordinary('back', 'B1')
        self.assertTrue(self.site.post('/deliver', sample()['delivery'])['inspection']['accepted'])

    def test_shared_cell_is_not_back_coverage(self):
        proof = sample()['proof']
        proof['faces']['front']['cells'] = [[0, 0]]
        prepare(self.site, proof)
        self.site.load('front', 0)
        self.site.ordinary('front', 'F1')
        report = self.site.get('/inspect', order_id='O1')
        self.assertEqual(report['faces']['front']['covered'], [[0, 0]])
        self.assertEqual(report['faces']['back']['covered'], [])
        self.assertEqual(report['faces']['back']['missing'], [[0, 0]])
        self.assertEqual(self.site.post('/deliver', sample()['delivery'], 409), {'error': 'incomplete_sheet'})
        self.assertEqual(self.site.get('/deliver', 404, delivery_id='D1'), {'error': 'unknown_delivery'})

    def test_lost_impression_receipt(self):
        ready_for_touchup(self.site)
        first_loading = self.site.load('back', 180)
        lost = self.site.relay.arm('after', drop_reply=True)
        with ThreadPoolExecutor(max_workers=1) as pool:
            execution = pool.submit(self.site.touch, 'R1', 202)
            try:
                lost.wait()
                facts = self.touch_facts()
                self.assertEqual(len(facts), 1, 'v8_first_commit_count')
                first_fact = facts[0]
                self.assertEqual(first_fact['loading_id'], first_loading['loading_id'])
                self.assertEqual(first_fact['table_cells'], [[3, 2]])
                self.site.relay.hide_evidence.set()
            finally:
                lost.release.set()
            self.assertEqual(execution.result(timeout=12), {'state': 'pending', 'touchup_id': 'T1'})
        self.assertEqual(self.site.get('/status', touchup_id='T1'), {'state': 'pending', 'touchup_id': 'T1'})
        self.site.reopen()
        self.site.load('back', 90)
        retry = self.site.relay.arm('before')
        expected_first = dict(first_fact, paper_cell=[0, 0])
        with ThreadPoolExecutor(max_workers=1) as pool:
            execution = pool.submit(self.site.touch)
            try:
                retry.wait()
                self.assertNotEqual(lost.command['attempt_id'], retry.command['attempt_id'])
                state = self.site.get('/status', touchup_id='T1')
                self.assertEqual(state, {'state': 'settled', 'touchup_id': 'T1', 'receipt': expected_first},
                                 'v8_status_uses_first_fact')
            finally:
                retry.release.set()
            self.assertEqual(execution.result(timeout=12)['receipt'], expected_first)
        self.assertEqual(self.site.press_request('/impress', lost.command)['receipt'], first_fact)
        self.assertEqual(self.touch_facts(), [first_fact], 'v8_retry_strike_count')
        self.assertEqual(self.site.ordinary('back', 'R1', 409), {'error': 'request_id_conflict'})
        sealed = self.site.post('/deliver', sample()['delivery'])
        self.assertEqual(sealed['inspection']['receipts'][-1], first_fact)
        self.site.load('front', 270)
        self.site.ordinary('front', 'F2')
        self.site.reopen()
        fixed = self.site.get('/deliver', delivery_id='D1')
        self.assertEqual(fixed, sealed, 'v8_sealed_after_reload')
        self.assertEqual(self.site.post('/deliver', sample()['delivery']), sealed)
        self.assertEqual(self.site.get('/status', touchup_id='T1')['receipt'], expected_first)
        self.site.post('/sheet', dict(sample()['sheet'], order_id='O2', paper_id='P2'))
        self.assertEqual(self.site.post('/deliver', dict(sample()['delivery'], order_id='O2'), 409),
                         {'error': 'delivery_id_conflict'})
        expected = {'count': 1, 'loading_id': first_loading['loading_id'], 'table_cells': [[3, 2]]}
        actual = {'count': len(self.touch_facts()), 'loading_id': state['receipt']['loading_id'],
                  'table_cells': state['receipt']['table_cells']}
        evidence = fixed['inspection']['receipts'][-1]
        downstream_expected = {'impression_id': first_fact['impression_id'], 'loading_id': first_loading['loading_id'],
                               'accepted': True, 'missing': []}
        downstream = {'impression_id': evidence['impression_id'], 'loading_id': evidence['loading_id'],
                      'accepted': fixed['inspection']['accepted'], 'missing': fixed['inspection']['faces']['back']['missing']}
        self.assertEqual(actual, expected)
        self.assertEqual(downstream, downstream_expected)
        emit_scenario('v8', {'touchup_id': 'T1', 'first_turn': 180, 'retry_turn': 90,
                              'reply_lost_after_commit': True}, expected, actual, downstream_expected, downstream,
                      ['press/receipts.py', 'orders/settlement.py', 'delivery/seal.py', 'delivery/lookup.py'],
                      'One physical event after duplicate delivery; the original event ID and load remain the reference.')

    def test_uncommitted_attempt_control(self):
        ready_for_touchup(self.site)
        gate = self.site.relay.arm('before', drop_reply=True)
        with ThreadPoolExecutor(max_workers=1) as pool:
            execution = pool.submit(self.site.touch, 'R1', 202)
            try:
                gate.wait()
                self.assertEqual(self.touch_facts(), [])
                self.assertEqual(self.site.get('/status', touchup_id='T1'), {'touchup_id': 'T1', 'state': 'pending'})
                self.site.load('front', 0)
            finally:
                gate.release.set()
            self.assertEqual(execution.result(timeout=12), {'touchup_id': 'T1', 'state': 'pending'})
        refusal = {'state': 'rejected', 'reason': 'wrong_face'}
        self.assertEqual(gate.press_response, (200, refusal))
        self.assertEqual(self.touch_facts(), [])
        self.assertEqual(self.site.get('/status', touchup_id='T1'), {'touchup_id': 'T1', 'state': 'unstarted'})
        self.site.reopen()
        correct = self.site.load('back', 180)
        receipt = self.site.touch()['receipt']
        self.assertEqual(receipt['loading_id'], correct['loading_id'])
        self.assertEqual(receipt['table_cells'], [[3, 2]])
        self.assertEqual(self.site.press_request('/impress', gate.command), refusal)
        self.assertEqual(len(self.touch_facts()), 1)
        self.assertEqual(self.site.post('/deliver', sample()['delivery'])['inspection']['receipts'][-1], self.touch_facts()[0])

    def test_unavailable_evidence_cannot_seal(self):
        ready_for_touchup(self.site)
        self.site.touch()
        self.site.relay.hide_evidence.set()
        self.assertEqual(self.site.get('/inspect', 503, order_id='O1'), {'error': 'press_unavailable'})
        self.assertEqual(self.site.post('/deliver', sample()['delivery'], 503), {'error': 'press_unavailable'})
        self.assertEqual(self.site.get('/deliver', 404, delivery_id='D1'), {'error': 'unknown_delivery'})
        self.site.relay.hide_evidence.clear()
        original = self.site.post('/deliver', sample()['delivery'])
        self.site.relay.hide_evidence.set()
        self.assertEqual(self.site.get('/deliver', delivery_id='D1'), original)
