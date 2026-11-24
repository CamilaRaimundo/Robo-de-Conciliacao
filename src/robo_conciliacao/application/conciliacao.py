"""Conciliação: o que a fila diz que fez contra o que o portal diz que tem.

Sucesso na fila não é sucesso de negócio. A conciliação confere, item a item,
três números que precisam bater:

* **enviado**: itens carregados na fila;
* **feito pelo robô**: itens que a fila marca como `feito`;
* **efetivado no portal**: baixas que o portal confirma.

Diferença entre "feito" e "efetivado" é o problema que mais custa em RPA: o
robô acha que deu baixa, o sistema não tem. Aparece aqui, item por item.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from robo_conciliacao.domain.item import Estado
from robo_conciliacao.infrastructure.cliente_portal import ClienteDoPortal
from robo_conciliacao.infrastructure.fila import Fila


@dataclass
class RelatorioDeConciliacao:
    enviados: int
    feitos_pelo_robo: int
    efetivados_no_portal: int
    feito_sem_baixa_no_portal: list[str] = field(default_factory=list)

    @property
    def bate(self) -> bool:
        return (
            not self.feito_sem_baixa_no_portal
            and self.feitos_pelo_robo == self.efetivados_no_portal
        )


def conciliar(
    fila: Fila, portal: ClienteDoPortal, nosso_numero_de: dict[str, str]
) -> RelatorioDeConciliacao:
    contagem = fila.contagem()
    feitos = fila.ids_em(Estado.feito)
    sem_baixa = sorted(i for i in feitos if not portal.foi_baixada(nosso_numero_de[i]))
    return RelatorioDeConciliacao(
        enviados=sum(contagem.values()),
        feitos_pelo_robo=len(feitos),
        efetivados_no_portal=len(feitos) - len(sem_baixa),
        feito_sem_baixa_no_portal=sem_baixa,
    )
