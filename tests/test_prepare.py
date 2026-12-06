from tests.workshop import WorkshopTestCase, prepare, sample


class PrepareTests(WorkshopTestCase):
    def test_frozen_double_face_order(self):
        sheet = prepare(self.site)
        self.assertEqual(sheet, {'order_id': 'O1', 'paper_id': 'P1', 'edition_id': 'E1',
                                'source': '春季开放日原稿', 'faces': sample()['proof']['faces']})
        loading = self.site.load('front', 90)
        self.assertEqual(loading, {'loading_id': 1, 'paper_id': 'P1', 'face': 'front', 'turn': 90})
        user_edition = dict(sample()['proof'], edition_id='USER-EDITION', source='用户新增版')
        edition = self.site.post('/proof', user_edition)
        user_sheet = self.site.post('/sheet', {'order_id': 'USER-ORDER', 'paper_id': 'USER-PAPER',
                                               'edition_id': 'USER-EDITION'})
        user_loading = self.site.load('back', 270, 'USER-PAPER')
        self.site.reopen()
        self.site.reopen()
        self.assertEqual(self.site.get('/proof', edition_id='USER-EDITION'), edition)
        self.assertEqual(self.site.get('/sheet', order_id='USER-ORDER'), user_sheet)
        self.assertEqual(self.site.get('/sheet', order_id='O1'), sheet)
        self.assertEqual(self.site.get('/load'), {'loading': user_loading})

    def test_outside_cell(self):
        valid = sample()['proof']
        self.site.post('/proof', valid)
        for index, wrong in enumerate(([4, 1], [0, 3], [-1, 0])):
            with self.subTest(cell=wrong):
                edition_id = f'BAD-{index}'
                bad = dict(valid, edition_id=edition_id)
                bad['faces']['back']['cells'] = [wrong]
                self.assertEqual(self.site.post('/proof', bad, 400), {'error': 'outside_layout'})
                self.assertEqual(self.site.get('/proof', 404, edition_id=edition_id), {'error': 'unknown_edition'})
                valid = sample()['proof']
        self.assertEqual(self.site.post('/sheet', sample()['sheet'])['faces'], sample()['proof']['faces'])

    def test_edition_pin_and_sheet_reissue(self):
        original = prepare(self.site)
        second = dict(sample()['proof'], edition_id='E2', source='改版原稿')
        second['faces']['back']['cells'] = [[2, 0]]
        self.site.post('/proof', second)
        self.assertEqual(self.site.post('/sheet', sample()['sheet']), original)
        new_sheet = dict(sample()['sheet'], order_id='O2', paper_id='P2', edition_id='E2')
        self.assertEqual(self.site.post('/sheet', new_sheet)['faces']['back']['cells'], [[2, 0]])
        self.assertEqual(self.site.post('/sheet', dict(new_sheet, order_id='O1'), 409),
                         {'error': 'order_id_conflict'})
        self.assertEqual(self.site.post('/sheet', dict(new_sheet, order_id='O3', edition_id='MISSING'), 404),
                         {'error': 'unknown_edition'})
        self.site.reopen()
        self.assertEqual(self.site.post('/sheet', sample()['sheet']), original)

    def test_invalid_load_keeps_current(self):
        prepare(self.site)
        loading = self.site.load('front', 90)
        self.assertEqual(self.site.post('/load', {'paper_id': 'P2', 'face': 'back', 'turn': 180}, 404),
                         {'error': 'unknown_paper'})
        self.assertEqual(self.site.post('/load', {'paper_id': 'P1', 'face': 'back', 'turn': 45}, 400),
                         {'error': 'invalid_turn'})
        self.assertEqual(self.site.post('/load', {'paper_id': 'P1', 'face': 'obverse', 'turn': 0}, 400),
                         {'error': 'invalid_face'})
        self.assertEqual(self.site.get('/load'), {'loading': loading})
        self.assertEqual(self.site.load('back', 180)['loading_id'], loading['loading_id'] + 1)

    def test_empty_targets_and_invalid_face_data(self):
        empty = dict(sample()['proof'], edition_id='EMPTY')
        empty['faces']['front']['cells'] = []
        empty['faces']['back']['cells'] = []
        self.assertEqual(self.site.post('/proof', empty)['faces'], empty['faces'])
        self.site.post('/sheet', dict(sample()['sheet'], edition_id='EMPTY'))
        result = self.site.get('/inspect', order_id='O1')
        self.assertTrue(result['accepted'])
        self.assertEqual(result['defects'], [])
        self.assertEqual(result['faces']['front']['missing'], [])
        self.assertEqual(result['faces']['back']['covered'], [])
        missing_face = {'edition_id': 'BAD', 'source': 'bad', 'faces': {'front': empty['faces']['front']}}
        self.assertEqual(self.site.post('/proof', missing_face, 400), {'error': 'two_faces_required'})
        invalid = dict(sample()['proof'], edition_id='INVALID')
        invalid['faces']['front']['cells'] = [[True, 1]]
        self.assertEqual(self.site.post('/proof', invalid, 400), {'error': 'invalid_cell'})
