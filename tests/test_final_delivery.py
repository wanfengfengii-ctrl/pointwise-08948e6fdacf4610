import unittest
from tempfile import TemporaryDirectory

from samples.final_delivery import (DELIVERY, DAMAGE, Fixture, assert_manifest,
                                    check_cutover, check_damage_first,
                                    check_changed, check_relay, origins,
                                    prepare_paper, restore)
from tests.relay import request_json
from tests.workshop import WorkshopTestCase


class PilotSheetTests(WorkshopTestCase):
    def test_final_delivery_flag_validation_and_paper_rules(self):
        self.site.post('/proof', {
            'edition_id': 'E1', 'source': '活动卡原稿',
            'faces': {'front': {'width': 4, 'height': 3, 'cells': []},
                      'back': {'width': 4, 'height': 3, 'cells': [[0, 0], [1, 0]]}},
        })
        self.site.post('/sheet', {'order_id': 'BAD', 'paper_id': 'PB',
                                  'edition_id': 'E1', 'final_delivery': 1}, 400)
        self.site.post('/sheet', {'order_id': 'BAD2', 'paper_id': 'PB2',
                                   'edition_id': 'E1', 'final_delivery': 'true'}, 400)
        # false and omitted are equivalent for a fresh ordinary sheet.
        self.site.post('/sheet', {'order_id': 'N1', 'paper_id': 'PN1',
                                  'edition_id': 'E1', 'final_delivery': False})
        self.site.post('/sheet', {'order_id': 'N2', 'paper_id': 'PN2',
                                  'edition_id': 'E1'})
        # Enabling on an already sheeted paper is a qualification conflict.
        self.site.post('/sheet', {'order_id': 'P9', 'paper_id': 'PN1',
                                  'edition_id': 'E1', 'final_delivery': True}, 409)
        sheet = self.site.post('/sheet', {'order_id': 'O1', 'paper_id': 'P1',
                                           'edition_id': 'E1', 'final_delivery': True})
        self.assertEqual(set(sheet), {'order_id', 'paper_id', 'edition_id',
                                      'source', 'faces'})
        self.assertEqual(self.site.post('/sheet', {'order_id': 'O1', 'paper_id': 'P1',
                                                   'edition_id': 'E1',
                                                   'final_delivery': True}), sheet)
        self.site.post('/sheet', {'order_id': 'O1', 'paper_id': 'P2',
                                  'edition_id': 'E1', 'final_delivery': True}, 409)
        # A second order (even ordinary) on a pilot paper is rejected.
        self.site.post('/sheet', {'order_id': 'DUP', 'paper_id': 'P1',
                                  'edition_id': 'E1'}, 409)

    def test_damage_validation_conflicts_and_idempotency(self):
        prepare_paper(self.site)
        press = self.site.press.url
        self.assertEqual(request_json(press, '/damage', dict(DAMAGE, face='obverse'))[0], 400)
        self.assertEqual(request_json(press, '/damage', dict(DAMAGE, cell=[0, 'x']))[0], 400)
        self.assertEqual(request_json(press, '/damage', dict(DAMAGE, damage_id=''))[0], 400)
        code, _ = request_json(press, '/damage',
                               dict(DAMAGE, order_id='NOPE', paper_id='PN'))
        self.assertEqual(code, 404)
        code, _ = request_json(press, '/damage',
                               dict(DAMAGE, damage_id='M9', cell=[9, 9]))
        self.assertEqual(code, 409)
        code, damage = request_json(press, '/damage', DAMAGE)
        self.assertEqual(code, 200)
        self.assertEqual(damage, DAMAGE)
        code, again = request_json(press, '/damage', DAMAGE)
        self.assertEqual((code, again), (200, damage))
        self.assertEqual(request_json(press, '/damage', dict(DAMAGE, cell=[1, 0]))[0], 409)
        self.assertEqual(request_json(press, '/damage',
                                      dict(DAMAGE, damage_id='M2', cell=[1, 0]))[0], 409)
        # The original first impression remains re-claimable.
        original = self.site.facts()[0]
        self.assertEqual(self.site.ordinary('back', 'B1')['receipt'], original)


class PilotDamageDeliveryTests(WorkshopTestCase):
    def test_damage_first_repair_seal_reopen_and_duplicate_delivery(self):
        original = prepare_paper(self.site)
        damage = self.site.press_request('/damage', DAMAGE)
        check = self.site.get('/inspect', order_id='O1')
        self.assertEqual(check['faces']['back']['missing'], [[0, 0]])
        self.assertEqual(origins(check), {(1, 0): [original['impression_id']]})
        repaired = restore(self.site)
        delivered = self.site.post('/deliver', DELIVERY)
        assert_manifest(delivered, damage, original, repaired)
        self.site.reopen()
        self.assertEqual(self.site.post('/deliver', DELIVERY), delivered)
        self.assertEqual(self.site.get('/deliver', delivery_id='D1'), delivered)
        self.assertEqual(self.site.press_request('/damage', DAMAGE), damage)
        self.site.post('/deliver', {'delivery_id': 'D3', 'order_id': 'O1'}, 409)

    def test_clean_pilot_delivery_establishes_press_lock(self):
        original = prepare_paper(self.site)
        sealed = self.site.post('/deliver', DELIVERY)
        self.assertIsNone(sealed['inspection']['damage'])
        self.assertEqual(origins(sealed['inspection']),
                         {(0, 0): [original['impression_id']],
                          (1, 0): [original['impression_id']]})
        refused = self.site.ordinary('back', 'NEW', 409)
        self.assertEqual(refused['error'], 'paper_finalized')
        self.assertEqual(self.site.ordinary('back', 'B1')['receipt'], original)
        self.assertEqual(request_json(self.site.press.url, '/damage', DAMAGE)[0], 409)
        self.assertEqual(self.site.facts(), [original])
        self.site.reopen()
        self.assertEqual(self.site.ordinary('back', 'NEW2', 409)['error'], 'paper_finalized')
        self.assertEqual(self.site.ordinary('back', 'B1')['receipt'], original)
        self.assertEqual(self.site.get('/deliver', delivery_id='D1'), sealed)
        self.site.post('/deliver', {'delivery_id': 'D3', 'order_id': 'O1'}, 409)


class ProvidedDrillTests(unittest.TestCase):
    """Run the task's own acceptance drills under the project verify entry."""

    def test_check_relay(self):
        with TemporaryDirectory() as directory, Fixture(directory) as site:
            check_relay(site)

    def test_check_pilot(self):
        with TemporaryDirectory() as directory, Fixture(directory) as site:
            check_damage_first(site)

    def test_check_changed_race(self):
        with TemporaryDirectory() as directory, Fixture(directory) as site:
            check_changed(site, None)

    def test_check_changed_readback_gate(self):
        with TemporaryDirectory() as directory, Fixture(directory) as site:
            check_changed(site, '/evidence/sheet')

    def test_check_cutover_reply_loss(self):
        with TemporaryDirectory() as directory, Fixture(directory) as site:
            check_cutover(site, 'POST', '/cutover')


if __name__ == '__main__':
    unittest.main()
