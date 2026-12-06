import argparse
from contextlib import closing

from delivery.lookup import get_delivery
from delivery.seal import DeliveryPending, init_deliveries, seal_delivery
from inspection.recheck import init_inspections, inspect_sheet
from orders.attempts import init_order_attempts
from orders.issue import get_sheet_order, init_sheet_orders, is_known_paper, issue_sheet
from orders.press_client import PressClient
from orders.settlement import execute_order, get_touchup_status, init_settlements
from orders.touchup import init_touchup_orders, issue_touchup
from press.coordinates import normalize_turn
from proof.layout import require_face
from proof.registration import register_proof
from proof.revisions import get_edition, init_editions
from wire import JsonHandler, connect, identifier, local_server, one_query


class WorkshopHandler(JsonHandler):
    def do_POST(self):
        self.handle_json('POST')

    def do_GET(self):
        self.handle_json('GET')

    def dispatch(self, method, path, query, body):
        with closing(connect(self.server.database)) as db:
            press = self.server.press
            if method == 'POST':
                return self._post(db, press, path, body)
            return 200, self._get(db, press, path, query)

    def _post(self, db, press, path, body):
        if path == '/proof':
            return 200, register_proof(db, body).as_dict()
        if path == '/sheet':
            return 200, issue_sheet(db, body, press).as_dict()
        if path == '/load':
            paper_id = identifier(body.get('paper_id'), 'paper_id')
            if not is_known_paper(db, paper_id):
                raise KeyError('unknown_paper')
            face = require_face(body.get('face'))
            turn = normalize_turn(body.get('turn'))
            return 200, press.load_paper(paper_id, face, turn)
        if path == '/impress':
            result = execute_order(db, press, body)
            code = {'settled': 200, 'pending': 202, 'rejected': 409}[result['state']]
            return code, result
        if path == '/touchup':
            return 200, issue_touchup(db, press, body).as_dict()
        if path == '/deliver':
            delivery_id = identifier(body.get('delivery_id'), 'delivery_id')
            order_id = identifier(body.get('order_id'), 'order_id')
            outcome = seal_delivery(db, press, delivery_id, order_id)
            if isinstance(outcome, DeliveryPending):
                return 202, {'state': 'pending'}
            return 200, outcome.as_dict()
        raise KeyError('unknown_path')

    def _get(self, db, press, path, query):
        if path == '/proof':
            return get_edition(db, one_query(query, 'edition_id')).as_dict()
        if path == '/sheet':
            return get_sheet_order(db, one_query(query, 'order_id')).as_dict()
        if path == '/load':
            return press.query_loading()
        if path == '/inspect':
            sheet = get_sheet_order(db, one_query(query, 'order_id'))
            return inspect_sheet(db, press, sheet).as_dict()
        if path == '/status':
            return get_touchup_status(db, press, one_query(query, 'touchup_id'))
        if path == '/deliver':
            return get_delivery(db, one_query(query, 'delivery_id')).as_dict()
        raise KeyError('unknown_path')


def init_workshop(database):
    with closing(connect(database)) as db, db:
        init_editions(db)
        init_sheet_orders(db)
        init_touchup_orders(db)
        init_order_attempts(db)
        init_settlements(db)
        init_inspections(db)
        init_deliveries(db)


def serve_workshop(database, port, press_url):
    press = PressClient(press_url)
    init_workshop(database)
    server = local_server(port, WorkshopHandler, database)
    server.press = press
    return server


def main():
    parser = argparse.ArgumentParser(description='Run the workshop HTTP service')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, default=8120)
    parser.add_argument('--press-url', default='http://127.0.0.1:8121')
    args = parser.parse_args()
    with serve_workshop(args.db, args.port, args.press_url) as server:
        server.serve_forever()


if __name__ == '__main__':
    main()
