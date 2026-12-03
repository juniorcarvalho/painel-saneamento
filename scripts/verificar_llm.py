"""Verificação real separada dos testes unitários; bloqueia sockets externos.

A comparação com o Qwen2.5-1.5B-Instruct (docs/llm_local.md) foi executada no
commit 9bfafe5 (21/11/2026); o candidato saiu do código depois da escolha.
"""
import json
import resource
import socket
import sys
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import torch
from src.llm_service import ServicoResumoLocal

def bloquear(*args, **kwargs):
    raise RuntimeError('Rede bloqueada durante verificação offline')

def avaliar_modelo():
    socket.socket.connect = bloquear
    torch.manual_seed(42)
    torch.set_num_threads(4)
    inicio = time.monotonic()
    s = ServicoResumoLocal()
    s.carregar()
    print(json.dumps({'modelo': s.modelo, 'revisao': s.revisao, 'carregamento_s': time.monotonic() - inicio, 'rss_carregamento_mib': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024}), flush=True)
    for entrada in json.loads(Path('tests/fixtures/textos_saneamento.json').read_text()):
        inicio = time.monotonic()
        try:
            resultado = s.resumir(entrada['texto'])
        except Exception as exc:
            resultado = f'{type(exc).__name__}: {exc}'
        print(json.dumps({'modelo': s.modelo, 'texto': entrada['texto'], 'resultado': resultado, 'latencia_s': time.monotonic() - inicio, 'rss_max_mib': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024}, ensure_ascii=False), flush=True)
    s.fechar()

if __name__ == '__main__':
    avaliar_modelo()
