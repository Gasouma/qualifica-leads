"""Sessões em memória (histórico curto com TTL) e limite de taxa por IP."""
from __future__ import annotations

import threading
import time
from collections import deque


class Sessoes:
    def __init__(self, ttl_s: int = 1800, max_sessoes: int = 1000):
        self.ttl, self.max = ttl_s, max_sessoes
        self._d: dict[str, tuple[float, list]] = {}
        self._lock = threading.Lock()

    def obter(self, chave: str) -> list:
        """Devolve a lista de histórico da sessão (cria se não existir/expirou). Renova o TTL."""
        agora = time.monotonic()
        with self._lock:
            if len(self._d) >= self.max:
                self._limpar(agora)
            ts, hist = self._d.get(chave, (0, None))
            if hist is None or agora - ts > self.ttl:
                hist = []
            self._d[chave] = (agora, hist)
            return hist

    def apagar(self, chave: str) -> None:
        with self._lock:
            self._d.pop(chave, None)

    def _limpar(self, agora: float) -> None:
        for k in [k for k, (ts, _) in self._d.items() if agora - ts > self.ttl]:
            del self._d[k]
        while len(self._d) >= self.max:  # ainda cheio: descarta a mais antiga
            del self._d[min(self._d, key=lambda k: self._d[k][0])]


class LimiteTaxa:
    def __init__(self, maximo: int = 20, janela_s: int = 600):
        self.maximo, self.janela = maximo, janela_s
        self._d: dict[str, deque] = {}
        self._lock = threading.Lock()

    def permitir(self, chave: str) -> bool:
        agora = time.monotonic()
        with self._lock:
            q = self._d.setdefault(chave, deque())
            while q and agora - q[0] > self.janela:
                q.popleft()
            if len(q) >= self.maximo:
                return False
            q.append(agora)
            if len(self._d) > 5000:  # evita crescer sem limite
                for k in [k for k, v in self._d.items() if not v or agora - v[-1] > self.janela]:
                    del self._d[k]
            return True
