import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient, models as m

from app.main import app
from app.rag import bm25, pipeline, store


def unit(index):
    v = [0.0] * store.EMBED_DIM
    v[index] = 1.0
    return v


def test_modes(monkeypatch):
    client = QdrantClient(':memory:')
    monkeypatch.setattr(store, 'get_client', lambda: client)
    store.upsert([m.PointStruct(id=i, vector=unit(i), payload={'text': text})
                  for i, text in enumerate(['语义', '认证 rag_chunk_overlap V5.8.2'])], collection='kb')
    api = TestClient(app)
    def search(mode, question='rag_chunk_overlap'):
        return api.post('/api/knowledge/bases/kb/search', json={'question': question, 'mode': mode, 'top_k': 1})
    monkeypatch.setattr(pipeline, 'embed_query', lambda q: pytest.fail('BM25 should not embed'))
    assert search('wrong').status_code == 422
    assert search('bm25', '无匹配xyz').json()['hits'] == []
    assert search('bm25', '认证').json()['hits'][0]['id'] == '1'
    assert search('bm25', 'v5.8.2').json()['hits'][0]['bm25_score'] > 0
    monkeypatch.setattr(pipeline, 'embed_query', lambda q: unit(0))
    assert search('dense').json()['hits'][0]['id'] == '0'
    hit, = search('hybrid').json()['hits']
    assert (hit['id'], hit['rank'], hit['dense_rank'], hit['bm25_rank']) == ('1', 1, 2, 1)
    assert hit['rrf_score'] == hit['score'] == pytest.approx(1/2 + 1/3)
    assert search('hybrid', '!!!').json()['hits'][0]['id'] == '0'
    def tuned(**params):
        return api.post('/api/knowledge/bases/kb/search', json={
            'question': 'rag_chunk_overlap', 'mode': 'hybrid', 'top_k': 1, **params})
    assert tuned(rrf_k=0).status_code == 422
    assert tuned(candidate_factor=11).status_code == 422
    assert tuned(bm25_weight=0.1).json()['hits'][0]['id'] == '0'
    result = tuned(candidate_factor=1, rrf_k=10, bm25_weight=2).json()['hits'][0]
    assert result['id'] == '1' and 'dense_rank' not in result
    assert result['score'] == pytest.approx(0.2)
    client.close()


def test_old_collection(tmp_path, monkeypatch):
    c = QdrantClient(path=str(tmp_path))
    monkeypatch.setattr(store, 'get_client', lambda: c)
    c.create_collection('old', vectors_config=m.VectorParams(size=store.EMBED_DIM, distance=m.Distance.COSINE))
    c.upsert('old', [m.PointStruct(id=i, vector=unit(0), payload={'text': f'term{i}'}) for i in range(257)])
    def lookup():
        return pipeline.retrieve('term256', collection='old', mode='bm25')
    assert lookup()[0]['id'] == '256'
    c.close()
    c = QdrantClient(path=str(tmp_path))
    monkeypatch.setattr(c, 'update_vectors', lambda *a, **kw: pytest.fail('already indexed'))
    assert lookup()[0]['id'] == '256'
    assert c.retrieve('old', [256], with_vectors=True)[0].vector[''] == unit(0)
    c.close()
