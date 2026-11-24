"""Trava contra duas execuções do robô ao mesmo tempo.

Dois robôs na mesma fila, disparados por agendador e por uma pessoa ao mesmo
tempo, é a origem clássica de baixa duplicada. A trava é um arquivo criado com
`O_EXCL`: o sistema operacional garante que só um processo consegue criar.
Trava esquecida por uma execução que morreu é considerada velha depois de um
prazo e retomada.
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

PRAZO_DE_TRAVA_VELHA_S = 3600


class RoboJaRodando(RuntimeError):
    """Outra execução segura a trava."""


@contextmanager
def trava(caminho: Path, prazo_s: float = PRAZO_DE_TRAVA_VELHA_S) -> Iterator[None]:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    if caminho.exists() and time.time() - caminho.stat().st_mtime > prazo_s:
        caminho.unlink(missing_ok=True)
    try:
        descritor = os.open(caminho, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as erro:
        raise RoboJaRodando("já existe uma execução do robô em andamento") from erro
    try:
        os.write(descritor, str(os.getpid()).encode())
        os.close(descritor)
        yield
    finally:
        caminho.unlink(missing_ok=True)
