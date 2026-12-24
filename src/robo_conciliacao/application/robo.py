"""O robô, no desenho do REFramework (Robotic Enterprise Framework do UiPath).

    Init          trava a execução, devolve à fila o que ficou preso de antes
    Get           reserva o próximo item pendente
    Process       dá a baixa no portal
                    sucesso                 -> feito
                    exceção de negócio      -> erro_negocio (vai para uma pessoa)
                    exceção de sistema      -> pendente de novo, com espera
                                               crescente; passou do limite,
                                               erro_sistema
    End           solta a trava e devolve o resumo

Evidência de falha vai para o log com o id do item e o motivo, nunca com o
dado do item (valor, documento): evidência não pode virar vazamento.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from robo_conciliacao.domain.item import Estado, ExcecaoDeNegocio, ExcecaoDeSistema
from robo_conciliacao.infrastructure.cliente_portal import ClienteDoPortal
from robo_conciliacao.infrastructure.fila import Fila
from robo_conciliacao.infrastructure.trava import trava

_log = logging.getLogger("robo_conciliacao.robo")

MAX_TENTATIVAS = 3
ESPERA_BASE_S = 1.0
ESPERA_MAXIMA_S = 30.0
# Falhas de sistema seguidas que fazem o robô parar a execução inteira: o portal
# caiu, e insistir só gasta a fila e aciona o limite de taxa.
MAX_FALHAS_SEGUIDAS = 5


@dataclass
class Resumo:
    processados: int = 0
    feitos: int = 0
    erros_de_negocio: int = 0
    devolvidos_para_a_fila: int = 0
    erros_de_sistema: int = 0
    interrompido: bool = False
    motivos: dict[str, int] = field(default_factory=dict)


@dataclass
class Robo:
    fila: Fila
    portal: ClienteDoPortal
    arquivo_de_trava: Path
    dormir: Callable[[float], None] = time.sleep

    def _espera(self, tentativa: int) -> float:
        espera: float = ESPERA_BASE_S * float(2 ** (tentativa - 1))
        return min(espera, ESPERA_MAXIMA_S)

    def executar(self, limite_de_itens: int | None = None) -> Resumo:
        resumo = Resumo()
        with trava(self.arquivo_de_trava):
            presos = self.fila.devolver_presos()
            if presos:
                _log.warning("itens presos devolvidos à fila", extra={"itens": presos})
            falhas_seguidas = 0
            while limite_de_itens is None or resumo.processados < limite_de_itens:
                baixa = self.fila.reservar()
                if baixa is None:
                    break
                resumo.processados += 1
                _, tentativas = self.fila.estado_de(baixa.id)
                try:
                    recibo = self.portal.baixar(baixa)
                except ExcecaoDeNegocio as erro:
                    falhas_seguidas = 0
                    self.fila.mover(baixa.id, Estado.erro_negocio, str(erro))
                    resumo.erros_de_negocio += 1
                    resumo.motivos[str(erro)] = resumo.motivos.get(str(erro), 0) + 1
                    _log.info("erro de negócio", extra={"item": baixa.id, "motivo": str(erro)})
                    continue
                except ExcecaoDeSistema as erro:
                    falhas_seguidas += 1
                    if tentativas >= MAX_TENTATIVAS:
                        self.fila.mover(baixa.id, Estado.erro_sistema, str(erro))
                        resumo.erros_de_sistema += 1
                    else:
                        self.fila.mover(baixa.id, Estado.pendente, str(erro))
                        resumo.devolvidos_para_a_fila += 1
                    _log.warning(
                        "erro de sistema",
                        extra={"item": baixa.id, "tentativa": tentativas, "motivo": str(erro)},
                    )
                    if falhas_seguidas >= MAX_FALHAS_SEGUIDAS:
                        resumo.interrompido = True
                        _log.error("portal instável: execução interrompida")
                        break
                    self.dormir(self._espera(tentativas))
                    continue
                falhas_seguidas = 0
                self.fila.mover(baixa.id, Estado.feito, recibo)
                resumo.feitos += 1
        return resumo
