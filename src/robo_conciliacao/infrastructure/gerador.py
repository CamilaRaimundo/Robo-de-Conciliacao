"""Lote simulado de baixas e o cadastro de boletos do portal.

Uma parte do lote vem com defeito de propósito, como chega na vida real:
valor diferente do boleto (digitação, juros não somados) e boleto que o portal
não conhece. É o que o robô precisa mandar para erro de negócio.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import date, timedelta

from robo_conciliacao.domain.item import Baixa

FRACAO_VALOR_DIVERGENTE = 0.05
FRACAO_BOLETO_INEXISTENTE = 0.03


@dataclass(frozen=True)
class Lote:
    baixas: list[Baixa]
    boletos: dict[str, int]
    divergentes: set[str]
    inexistentes: set[str]


def gerar(itens: int, semente: int = 20261016) -> Lote:
    if itens < 1:
        raise ValueError("o lote precisa de pelo menos um item")
    sorteio = random.Random(semente)
    inicio = date(2026, 11, 1)
    baixas: list[Baixa] = []
    boletos: dict[str, int] = {}
    divergentes: set[str] = set()
    inexistentes: set[str] = set()
    for numero in range(1, itens + 1):
        id_item = f"BX{numero:07d}"
        nosso_numero = f"{sorteio.randrange(10**11, 10**12):012d}"
        valor = sorteio.randrange(5_000, 500_000)
        sorte = sorteio.random()
        if sorte < FRACAO_BOLETO_INEXISTENTE:
            inexistentes.add(id_item)
        else:
            boletos[nosso_numero] = valor
            if sorte < FRACAO_BOLETO_INEXISTENTE + FRACAO_VALOR_DIVERGENTE:
                valor += sorteio.randrange(1, 2_000)
                divergentes.add(id_item)
        pago_em = inicio + timedelta(days=sorteio.randrange(0, 20))
        baixas.append(Baixa(id_item, nosso_numero, valor, pago_em))
    return Lote(baixas, boletos, divergentes, inexistentes)
