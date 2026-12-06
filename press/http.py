import argparse
from contextlib import closing

from press.cutover import CUTOVER_PATHS, cutover_delivery, init_cutover, register_pilot_sheet
from press.damage import init_damages, list_sheet_damages, register_damage
from press.impressions import ImpressionCommand, execute_impression, init_impressions
from press.loading import get_active_loading, init_loadings, load_paper
from press.receipts import (init_press_receipts, lookup_attempt, read_sheet_evidence,
                            read_touchup_evidence)
from wire import JsonHandler, connect, local_server, one_query, positive_id


class PressHandler(JsonHandler):
    def do_POST(self):
        self.handle_json('POST')

    def do_GET(self):
        self.handle_json('GET')

    def dispatch(self, method, path, query, body):
        with closing(connect(self.server.database)) as db:
            if method == 'POST' and path == '/load':
                new = load_paper(db, body.get('paper_id'), body.get('face'), body.get('turn'))
                return 200, new.as_dict()
            if method == 'POST' and path == '/impress':
                return 200, execute_impression(db, ImpressionCommand.parse(body))
            if method == 'POST' and path == '/damage':
                return 200, register_damage(db, body)
            if method == 'POST' and path == '/pilot-sheet':
                return 200, register_pilot_sheet(db, body)
            if method == 'POST' and path in CUTOVER_PATHS:
                return 200, cutover_delivery(db, body)
            if method == 'GET':
                return 200, self._read(db, path, query)
            raise KeyError('unknown_path')

    def _read(self, db, path, query):
        if path == '/load':
            current = get_active_loading(db)
            return {'loading': current.as_dict() if current else None}
        if path == '/evidence/attempt':
            raw = one_query(query, 'attempt_id')
            attempt_id = positive_id(int(raw), 'attempt_id')
            attempt = lookup_attempt(db, attempt_id)
            return {'outcome': attempt.outcome if attempt else None}
        if path == '/evidence/touchup':
            receipt = read_touchup_evidence(db, one_query(query, 'touchup_id'))
            return {'receipt': receipt.as_dict() if receipt else None}
        if path == '/evidence/sheet':
            order_id = one_query(query, 'order_id')
            paper_id = one_query(query, 'paper_id')
            receipts = read_sheet_evidence(db, order_id, paper_id)
            damages = list_sheet_damages(db, order_id, paper_id)
            return {'receipts': [receipt.as_dict() for receipt in receipts],
                    'damages': damages}
        raise KeyError('unknown_path')


def init_press(database):
    with closing(connect(database)) as db, db:
        init_loadings(db)
        init_impressions(db)
        init_press_receipts(db)
        init_damages(db)
        init_cutover(db)


def serve_press(database, port):
    init_press(database)
    return local_server(port, PressHandler, database)


def main():
    parser = argparse.ArgumentParser(description='Run the press HTTP service')
    parser.add_argument('--db', required=True)
    parser.add_argument('--port', type=int, default=8121)
    args = parser.parse_args()
    with serve_press(args.db, args.port) as server:
        server.serve_forever()


if __name__ == '__main__':
    main()
