"""Fila de itens em SQLite.

* **Carga idempotente**: carregar o mesmo arquivo duas vezes não duplica item
  (`INSERT OR IGNORE` pela chave do item).
* **Reserva atômica**: pegar o próximo item e marcá-lo como `processando` é um
  comando só (`UPDATE ... RETURNING`). Dois robôs nunca pegam o mesmo item.
* **Menos tentativas primeiro**: item que acabou de falhar vai para o fim da
  fila. Se o portal caiu, as falhas seguidas aparecem em itens diferentes e o
  robô para, em vez de gastar as tentativas de um item só e mandá-lo para
  tratamento manual sem culpa dele.
* **Estado conferido**: toda mudança passa pela máquina de estados do domínio.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterable, Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path

from robo_conciliacao.domain.item import Baixa, Estado, conferir_transicao

ESQUEMA = """
create table if not exists itens (
    id             text primary key,
    estado         text not null,
    tentativas     integer not null default 0,
    mensagem       text not null default '',
    dados          text not null,
    atualizado_em  text not null
);
create index if not exists itens_por_estado on itens (estado);
"""


def _agora() -> str:
    return datetime.now(UTC).isoformat()


class Fila:
    def __init__(self, caminho: Path) -> None:
        caminho.parent.mkdir(parents=True, exist_ok=True)
        self._caminho = caminho
        with self._conexao() as conexao:
            conexao.executescript(ESQUEMA)

    @contextmanager
    def _conexao(self) -> Iterator[sqlite3.Connection]:
        conexao = sqlite3.connect(self._caminho, isolation_level=None, timeout=10)
        try:
            conexao.execute("pragma journal_mode=wal")
            yield conexao
        finally:
            conexao.close()

    def carregar(self, baixas: Iterable[Baixa]) -> int:
        novas = 0
        with self._conexao() as conexao:
            for baixa in baixas:
                dados = json.dumps(
                    {
                        "nosso_numero": baixa.nosso_numero,
                        "valor_centavos": baixa.valor_centavos,
                        "pago_em": baixa.pago_em.isoformat(),
                    }
                )
                cursor = conexao.execute(
                    "insert or ignore into itens (id, estado, dados, atualizado_em) values (?, ?, ?, ?)",
                    (baixa.id, Estado.pendente.value, dados, _agora()),
                )
                novas += cursor.rowcount
        return novas

    def reservar(self) -> Baixa | None:
        with self._conexao() as conexao:
            linha = conexao.execute(
                """
                update itens set estado = ?, tentativas = tentativas + 1, atualizado_em = ?
                where id = (select id from itens where estado = ? order by tentativas, id limit 1)
                returning id, dados
                """,
                (Estado.processando.value, _agora(), Estado.pendente.value),
            ).fetchone()
        if linha is None:
            return None
        dados = json.loads(linha[1])
        return Baixa(
            linha[0],
            dados["nosso_numero"],
            dados["valor_centavos"],
            date.fromisoformat(dados["pago_em"]),
        )

    def estado_de(self, id_item: str) -> tuple[Estado, int]:
        with self._conexao() as conexao:
            linha = conexao.execute(
                "select estado, tentativas from itens where id = ?", (id_item,)
            ).fetchone()
        if linha is None:
            raise KeyError(id_item)
        return Estado(linha[0]), int(linha[1])

    def mover(self, id_item: str, para: Estado, mensagem: str = "") -> None:
        atual, _ = self.estado_de(id_item)
        conferir_transicao(atual, para)
        with self._conexao() as conexao:
            conexao.execute(
                "update itens set estado = ?, mensagem = ?, atualizado_em = ? where id = ? and estado = ?",
                (para.value, mensagem[:200], _agora(), id_item, atual.value),
            )

    def devolver_presos(self) -> int:
        """Item em `processando` sobrou de uma execução que caiu no meio: volta
        para a fila. É o passo Init do REFramework."""
        with self._conexao() as conexao:
            cursor = conexao.execute(
                "update itens set estado = ?, atualizado_em = ? where estado = ?",
                (Estado.pendente.value, _agora(), Estado.processando.value),
            )
        return cursor.rowcount

    def contagem(self) -> dict[str, int]:
        with self._conexao() as conexao:
            linhas = conexao.execute(
                "select estado, count(*) from itens group by estado"
            ).fetchall()
        saida = {estado.value: 0 for estado in Estado}
        saida.update({estado: int(n) for estado, n in linhas})
        return saida

    def ids_em(self, estado: Estado) -> set[str]:
        with self._conexao() as conexao:
            linhas = conexao.execute(
                "select id from itens where estado = ?", (estado.value,)
            ).fetchall()
        return {linha[0] for linha in linhas}
