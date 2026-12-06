"""Step 44 endpoint authentication and read-only contract, offline."""
from unittest.mock import patch
from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api.real_sgp4_screening import router


def main():
    app = FastAPI()
    app.include_router(router)
    minimal = {
        'mode': 'real_gp_sgp4_screening', 'pair_results': [],
        'pairs_screened': 0, 'objects_propagated': 0,
    }
    with patch.dict('os.environ', {
        'ORBITGUARD_OPERATOR_A_KEY': 'step44-operator-a-key',
        'ORBITGUARD_OPERATOR_B_KEY': 'step44-operator-b-key',
    }):
        with TestClient(app) as client:
            path = '/api/v1/coordination/real-data/stations/screening'
            with patch('app.api.real_sgp4_screening.screen_real_station_catalog', return_value=minimal) as fake:
                assert client.get(path).status_code == 401
                assert client.get(path, headers={'X-Operator-Key': 'wrong'}).status_code == 401
                a = client.get(path, headers={'X-Operator-Key': 'step44-operator-a-key'})
                b = client.get(path, headers={'X-Operator-Key': 'step44-operator-b-key'})
                assert a.status_code == b.status_code == 200, (a.text, b.text)
                assert a.json() == b.json()
                assert fake.call_count == 2
                assert client.post(path, headers={'X-Operator-Key': 'step44-operator-a-key'}).status_code == 405
    print('STEP 44 AUTHENTICATED READ-ONLY API SUCCESSFUL!')

if __name__ == '__main__': main()
