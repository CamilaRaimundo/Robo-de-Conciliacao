"""O item de trabalho do robô e a máquina de estados dele.

Todo robô sério trabalha por fila de itens com estado (é o que o Orchestrator
do UiPath faz com Queues). Assim dá para parar no meio e retomar sem refazer
nem duplicar, e no fim saber exatamente o que foi feito e o que falhou.

    pendente -> processando -> feito
                            -> erro_negocio   (dado errado: não adianta repetir)
                            -> pendente       (falha passageira: volta para a fila)
                            -> erro_sistema   (falhou passageiro vezes demais)

A diferença entre erro de negócio e erro de sistema é a pergunta mais comum de
entrevista de RPA: erro de negócio vai para uma pessoa resolver; erro de
sistema se resolve tentando de novo mais tarde.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from enum import StrEnum


class Estado(StrEnum):
    pendente = "pendente"
    processando = "processando"
    feito = "feito"
    erro_negocio = "erro_negocio"
    erro_sistema = "erro_sistema"


TRANSICOES: dict[Estado, frozenset[Estado]] = {
    Estado.pendente: frozenset({Estado.processando}),
    Estado.processando: frozenset(
        {Estado.feito, Estado.erro_negocio, Estado.pendente, Estado.erro_sistema}
    ),
    Estado.feito: frozenset(),
    Estado.erro_negocio: frozenset(),
    Estado.erro_sistema: frozenset({Estado.pendente}),
}


class TransicaoInvalida(ValueError):
    """Mudança de estado que a máquina não permite."""


def conferir_transicao(de: Estado, para: Estado) -> None:
    if para not in TRANSICOES[de]:
        raise TransicaoInvalida(f"{de.value} não pode ir para {para.value}")


class ExcecaoDeNegocio(Exception):
    """O dado está errado ou a regra impede. Repetir não resolve."""


class ExcecaoDeSistema(Exception):
    """Falha passageira (portal fora, lento, limite de taxa). Repetir resolve."""


@dataclass(frozen=True)
class Baixa:
    """Pagamento de boleto que precisa ser registrado no portal.

    Valor em centavos, inteiro: dinheiro em ponto flutuante soma 0,1 + 0,2 e dá
    0,30000000000000004.
    """

    id: str
    nosso_numero: str
    valor_centavos: int
    pago_em: date

    def __post_init__(self) -> None:
        if not self.id or not self.nosso_numero.isdigit():
            raise ValueError("baixa precisa de id e nosso número numérico")
        if self.valor_centavos <= 0:
            raise ValueError("valor da baixa precisa ser positivo")
