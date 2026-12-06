from tests.workshop import WorkshopTestCase, emit_scenario, prepare, sample


class PrintingTests(WorkshopTestCase):
    def test_two_faces(self):
        prepare(self.site)
        first_load = self.site.load('front', 90)
        first = self.site.ordinary('front', 'F1')['receipt']
        last_load = self.site.load('back', 270)
        last = self.site.ordinary('back', 'B1')['receipt']
        expected = {'front': [[2, 1], [1, 2]], 'back': [[0, 3]]}
        actual = {'front': first['table_cells'], 'back': last['table_cells']}
        self.assertEqual(actual, expected, 'v3_table_points')
        self.assertEqual((first['loading_id'], last['loading_id']),
                         (first_load['loading_id'], last_load['loading_id']))
        inspection = self.site.get('/inspect', order_id='O1')
        downstream_expected = {'front': [[1, 0], [2, 1]], 'back': [[0, 0]], 'accepted': True}
        downstream = {face: inspection['faces'][face]['covered'] for face in ('front', 'back')}
        downstream['accepted'] = inspection['accepted']
        self.assertEqual(downstream, downstream_expected, 'v3_paper_coverage')
        self.assertEqual(inspection['faces']['front']['missing'], [])
        self.assertEqual(inspection['faces']['back']['missing'], [])
        self.assertEqual(inspection['faces']['front']['origins'], [
            {'cell': [1, 0], 'impression_ids': [first['impression_id']]},
            {'cell': [2, 1], 'impression_ids': [first['impression_id']]},
        ])
        self.assertEqual([r['impression_id'] for r in inspection['receipts']],
                         [first['impression_id'], last['impression_id']])
        emit_scenario('v3', {'width': 4, 'height': 3, 'front_turn': 90, 'back_turn': 270},
                      expected, actual, downstream_expected, downstream,
                      ['press/impressions.py', 'press/coordinates.py', 'inspection/faces.py', 'inspection/recheck.py'],
                      'Hand-calculated rectangular rotations and independent expected paper cells.')

    def test_no_paper_or_other_paper(self):
        prepare(self.site)
        self.assertEqual(self.site.ordinary('front', 'F1', 409)['reason'], 'no_paper')
        other = dict(sample()['sheet'], order_id='O2', paper_id='P2')
        self.site.post('/sheet', other)
        self.site.load('front', 0, 'P2')
        self.assertEqual(self.site.ordinary('front', 'F1', 409)['reason'], 'wrong_paper')
        self.site.load('back', 0)
        self.assertEqual(self.site.ordinary('front', 'F1', 409)['reason'], 'wrong_face')
        self.assertEqual(self.site.facts(), [])
        self.assertEqual(self.site.facts('O2', 'P2'), [])
        good_load = self.site.load('front', 180)
        receipt = self.site.ordinary('front', 'F1')['receipt']
        self.assertEqual(receipt['loading_id'], good_load['loading_id'])
        self.site.load('back', 90)
        self.assertEqual(self.site.ordinary('front', 'F1')['receipt'], receipt)
        self.assertEqual(self.site.ordinary('back', 'F1', 409), {'error': 'request_id_conflict'})
        self.assertEqual(self.site.facts(), [receipt])
        self.assertEqual(self.site.get('/inspect', 404, order_id='UNKNOWN'), {'error': 'unknown_order'})

    def test_deduplicated_targets_and_multiple_origins(self):
        proof = sample()['proof']
        proof['faces']['front']['cells'].extend([[1, 0], [2, 1]])
        self.assertEqual(prepare(self.site, proof)['faces']['front']['cells'], [[1, 0], [2, 1]])
        self.site.load('front', 0)
        first = self.site.ordinary('front', 'F1')['receipt']
        self.site.load('front', 270)
        second = self.site.ordinary('front', 'F2')['receipt']
        self.assertEqual(second['table_cells'], [[1, 1], [0, 2]])
        front = self.site.get('/inspect', order_id='O1')['faces']['front']
        self.assertEqual(front['covered'], [[1, 0], [2, 1]])
        ids = [first['impression_id'], second['impression_id']]
        self.assertEqual(front['origins'], [{'cell': [1, 0], 'impression_ids': ids},
                                            {'cell': [2, 1], 'impression_ids': ids}])
