from concurrent.futures import ThreadPoolExecutor
import json
from threading import Event

import pytest
import torch
from src import llm_service
from src.llm_config import CANDIDATO_MODELO, CANDIDATO_REVISAO, MODELO, REVISAO, resolver_modelo
from src.llm_service import ServicoResumoLocal, EntradaLonga, TempoExcedido, Ocupado

class Tokenizer:
    def apply_chat_template(self, messages, **kwargs):
        assert kwargs['enable_thinking'] is False
        return 'prompt'
    def __call__(self, prompt, **kwargs): return {'input_ids': torch.tensor([[1,2,3]])}
    def decode(self, tokens, **kwargs):
        assert tokens.tolist() == [4]
        return self.output
    output = 'Resumo válido'

class Model:
    def generate(self, **kwargs): return torch.tensor([[1,2,3,4]])

def test_inferencia_e_trava():
    s = ServicoResumoLocal()
    s.tokenizer, s.model = Tokenizer(), Model()
    assert s.resumir('texto') == 'Resumo válido'
    s.max_tokens = 2
    with pytest.raises(EntradaLonga): s.resumir('texto')
    assert not s.lock.locked()
    s.max_tokens = 2048
    s.tokenizer.output = ''
    with pytest.raises(ValueError): s.resumir('texto')
    assert not s.lock.locked()
    s.lock.acquire()
    with pytest.raises(Ocupado): s.resumir('texto')
    s.lock.release()
    s.timeout = -1
    with pytest.raises(TempoExcedido): s.resumir('texto')
    assert not s.lock.locked()


def test_prazo_cooperativo(monkeypatch):
    agora = [100.0]
    monkeypatch.setattr(llm_service.time, 'monotonic', lambda: agora[0])
    s = ServicoResumoLocal()
    s.tokenizer = Tokenizer()

    class Cooperativo:
        def generate(self, **kwargs):
            criterio = kwargs['stopping_criteria']
            ids = kwargs['input_ids']
            assert not criterio(ids, None).all()
            agora[0] += s.timeout
            assert criterio(ids, None).all()
            return torch.tensor([[1, 2, 3, 4]])

    s.model = Cooperativo()
    with pytest.raises(TempoExcedido):
        s.resumir('texto')
    assert not s.lock.locked()


def test_concorrencia_mantem_trava_ate_terminar():
    iniciou, terminar = Event(), Event()
    s = ServicoResumoLocal()
    s.tokenizer = Tokenizer()

    class Lento:
        def generate(self, **kwargs):
            iniciou.set()
            assert terminar.wait(5)
            return torch.tensor([[1, 2, 3, 4]])

    s.model = Lento()
    with ThreadPoolExecutor(max_workers=1) as executor:
        trabalho = executor.submit(s.resumir, 'texto')
        try:
            assert iniciou.wait(5)
            with pytest.raises(Ocupado):
                s.resumir('outro texto')
            assert s.lock.locked()
            assert not trabalho.cancel()
            assert s.lock.locked()
        finally:
            terminar.set()
        assert trabalho.result(timeout=5) == 'Resumo válido'
    assert not s.lock.locked()


def test_catalogo_e_resolucao_de_modelos(monkeypatch, tmp_path):
    m, r, p = resolver_modelo()
    assert (m, r) == (MODELO, REVISAO)
    assert p.name == 'qwen3-0.6b'

    m2, r2, p2 = resolver_modelo(CANDIDATO_MODELO)
    assert (m2, r2) == (CANDIDATO_MODELO, CANDIDATO_REVISAO)
    assert p2.name == 'qwen2.5-1.5b-instruct'

    s = ServicoResumoLocal(modelo=CANDIDATO_MODELO, path=tmp_path)
    assert s.modelo == CANDIDATO_MODELO
    assert s.revisao == CANDIDATO_REVISAO
    assert s.path == tmp_path
    (tmp_path / 'manifesto.json').write_text('{"modelo": "outro", "revisao": "123"}')
    with pytest.raises(ValueError, match='Manifesto incompatível'):
        s.carregar()

    with pytest.raises(ValueError, match='Modelo não suportado'):
        resolver_modelo('Modelo/Inexistente')


def test_tipo_numerico_padrao_e_configuravel(monkeypatch, tmp_path):
    monkeypatch.delenv('SANEAMENTO_LLM_DTYPE', raising=False)
    assert ServicoResumoLocal().dtype == torch.bfloat16
    monkeypatch.setenv('SANEAMENTO_LLM_DTYPE', 'Float32')
    servico = ServicoResumoLocal(path=tmp_path)
    assert servico.dtype == torch.float32

    chamadas = []
    (tmp_path / 'manifesto.json').write_text(json.dumps({'modelo': servico.modelo, 'revisao': servico.revisao}))
    monkeypatch.setattr(llm_service.AutoTokenizer, 'from_pretrained', lambda *a, **k: Tokenizer())
    monkeypatch.setattr(llm_service.AutoModelForCausalLM, 'from_pretrained', lambda *a, **k: chamadas.append(k) or torch.nn.Linear(1, 1))
    servico.carregar()
    assert chamadas[0]['dtype'] == torch.float32

    monkeypatch.setenv('SANEAMENTO_LLM_DTYPE', 'float16')
    with pytest.raises(ValueError, match='SANEAMENTO_LLM_DTYPE'):
        ServicoResumoLocal()
