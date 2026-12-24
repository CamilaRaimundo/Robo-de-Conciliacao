"""Linha de comando do Robô de Conciliação.

    python -m robo_conciliacao demonstrar   lote simulado, portal instável no próprio processo, robô e conciliação
    python -m robo_conciliacao portal       sobe o portal simulado em 127.0.0.1 (para ver o robô por HTTP real)
    python -m robo_conciliacao rodar        roda o robô contra o portal em PORTAL_URL, com a fila em disco

Credencial do robô só pelo ambiente (`ROBO_USUARIO`, `ROBO_SENHA`), nunca por
argumento nem no código.
"""

from __future__ import annotations

import os
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, cast

import httpx
import typer
import uvicorn
from rich.console import Console
from starlette.testclient import TestClient

from robo_conciliacao.application.conciliacao import conciliar
from robo_conciliacao.application.robo import Robo
from robo_conciliacao.infrastructure.cliente_portal import ClienteDoPortal
from robo_conciliacao.infrastructure.fila import Fila
from robo_conciliacao.infrastructure.gerador import gerar
from robo_conciliacao.infrastructure.portal import Configuracao, criar_portal
from shared.execucao import atual, medir
from shared.registro import configurar
from shared.resultados import gravar_resultados

app = typer.Typer(
    help="Robô de conciliação. Dados simulados.", no_args_is_help=True, add_completion=False
)
console = Console()

PASTA = Path("data")


def _credencial() -> tuple[str, str]:
    usuario = os.environ.get("ROBO_USUARIO")
    senha = os.environ.get("ROBO_SENHA")
    if not usuario or not senha:
        raise typer.BadParameter("defina ROBO_USUARIO e ROBO_SENHA no ambiente")
    return usuario, senha


@app.callback()
def principal(verboso: Annotated[bool, typer.Option("--verboso", "-v")] = False) -> None:
    configurar("DEBUG" if verboso else "WARNING")


@app.command()
@medir("robo_conciliacao", "demonstrar")
def demonstrar(
    itens: Annotated[int, typer.Option(min=10, max=20_000)] = 2_000,
    instabilidade: Annotated[float, typer.Option(min=0.0, max=0.5)] = 0.1,
    semente: Annotated[int, typer.Option()] = 20261016,
    destino: Annotated[Path, typer.Option()] = Path("resultados/resultados.json"),
    pasta: Annotated[Path, typer.Option()] = PASTA,
) -> None:
    """Roda o fluxo inteiro com portal instável e grava os números."""
    lote = gerar(itens, semente)
    config = Configuracao(chance_de_503=instabilidade, semente=semente)
    portal_app = criar_portal(lote.boletos, config)
    # O cliente de teste do Starlette faz HTTP para o app em memória e tem a
    # mesma interface de httpx.Client; o tipo declarado é que vem do httpx2.
    http = cast(httpx.Client, TestClient(portal_app))
    portal = ClienteDoPortal(http, config.usuario, config.senha)
    pasta.mkdir(parents=True, exist_ok=True)
    banco = pasta / "fila-demonstracao.sqlite"
    banco.unlink(missing_ok=True)
    fila = Fila(banco)
    fila.carregar(lote.baixas)
    # A demonstração não espera de verdade entre tentativas.
    robo = Robo(fila, portal, pasta / "robo.lock", dormir=lambda _: None)
    execucoes = 0
    while fila.contagem()["pendente"] and execucoes < 20:
        robo.executar()
        execucoes += 1
    relatorio = conciliar(fila, portal, {b.id: b.nosso_numero for b in lote.baixas})
    contagem = fila.contagem()
    medicao = atual()
    for estado, quantidade in contagem.items():
        medicao.contar(estado, quantidade)

    console.print(f"itens: {itens}, execuções do robô: {execucoes}")
    for estado, quantidade in contagem.items():
        console.print(f"  {estado}: {quantidade}")
    console.print(f"conciliação bate: {relatorio.bate}")
    gravar_resultados(
        {
            "projeto": "Robo-de-Conciliacao",
            "dados": "simulados",
            "itens": itens,
            "chance_de_falha_do_portal": instabilidade,
            "execucoes_do_robo": execucoes,
            "estados": contagem,
            "defeitos_no_lote": {
                "valor_divergente": len(lote.divergentes),
                "boleto_inexistente": len(lote.inexistentes),
            },
            "baixas_efetivadas_no_portal": len(portal_app.state.portal.efetivadas),
            "conciliacao": {**asdict(relatorio), "bate": relatorio.bate},
        },
        destino,
    )


@app.command()
def portal(
    porta: Annotated[int, typer.Option(min=1024, max=65535)] = 8100, itens: int = 500
) -> None:
    """Sobe o portal simulado só em 127.0.0.1, com credencial do ambiente."""
    usuario, senha = _credencial()
    lote = gerar(itens)
    uvicorn.run(
        criar_portal(lote.boletos, Configuracao(usuario=usuario, senha=senha, chance_de_503=0.1)),
        host="127.0.0.1",
        port=porta,
    )


@app.command()
@medir("robo_conciliacao", "rodar")
def rodar(
    itens: Annotated[int, typer.Option(min=1, max=20_000)] = 500,
    pasta: Annotated[Path, typer.Option()] = PASTA,
) -> None:
    """Roda o robô contra o portal em PORTAL_URL (padrão http://127.0.0.1:8100)."""
    usuario, senha = _credencial()
    url = os.environ.get("PORTAL_URL", "http://127.0.0.1:8100")
    fila = Fila(pasta / "fila.sqlite")
    fila.carregar(gerar(itens).baixas)
    with httpx.Client(base_url=url) as http:
        resumo = Robo(fila, ClienteDoPortal(http, usuario, senha), pasta / "robo.lock").executar()
    atual().contar("feitos", resumo.feitos)
    console.print(asdict(resumo))
