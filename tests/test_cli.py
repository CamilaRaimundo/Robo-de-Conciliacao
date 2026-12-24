"""A linha de comando do Robô de Conciliação, com o portal simulado em memória."""

from __future__ import annotations

import json

import pytest
from starlette.testclient import TestClient
from typer.testing import CliRunner

from robo_conciliacao import cli
from robo_conciliacao.infrastructure.gerador import gerar
from robo_conciliacao.infrastructure.portal import Configuracao, criar_portal

runner = CliRunner()


@pytest.fixture
def credencial(monkeypatch):
    monkeypatch.setenv("ROBO_USUARIO", "robo")
    monkeypatch.setenv("ROBO_SENHA", "senha-de-teste")


class TestDemonstrar:
    def test_grava_resultados_e_a_conciliacao_bate(self, tmp_path):
        destino = tmp_path / "resultados.json"
        resultado = runner.invoke(
            cli.app,
            [
                "demonstrar",
                "--itens",
                "60",
                "--destino",
                str(destino),
                "--pasta",
                str(tmp_path / "dados"),
            ],
        )
        assert resultado.exit_code == 0, resultado.output
        dados = json.loads(destino.read_text(encoding="utf-8"))
        assert dados["itens"] == 60
        assert dados["dados"] == "simulados"
        assert dados["conciliacao"]["bate"] is True
        assert sum(dados["estados"].values()) == 60

    def test_modo_verboso_aceito(self, tmp_path):
        resultado = runner.invoke(
            cli.app,
            [
                "-v",
                "demonstrar",
                "--itens",
                "10",
                "--destino",
                str(tmp_path / "r.json"),
                "--pasta",
                str(tmp_path),
            ],
        )
        assert resultado.exit_code == 0, resultado.output


class TestCredencialSoPeloAmbiente:
    @pytest.mark.parametrize("comando", ["portal", "rodar"])
    def test_sem_credencial_recusa(self, comando, monkeypatch, tmp_path):
        monkeypatch.delenv("ROBO_USUARIO", raising=False)
        monkeypatch.delenv("ROBO_SENHA", raising=False)
        argumentos = [comando] + (["--pasta", str(tmp_path)] if comando == "rodar" else [])
        resultado = runner.invoke(cli.app, argumentos)
        assert resultado.exit_code != 0
        assert "ROBO_USUARIO" in resultado.output


class TestPortal:
    def test_sobe_so_em_localhost_com_a_credencial_do_ambiente(self, credencial, monkeypatch):
        chamadas: list[dict[str, object]] = []
        monkeypatch.setattr(cli.uvicorn, "run", lambda app, **kw: chamadas.append(kw))
        resultado = runner.invoke(cli.app, ["portal", "--porta", "8199", "--itens", "20"])
        assert resultado.exit_code == 0, resultado.output
        assert chamadas == [{"host": "127.0.0.1", "port": 8199}]


class TestRodar:
    def test_baixa_os_itens_no_portal(self, credencial, monkeypatch, tmp_path):
        lote = gerar(40)
        portal = criar_portal(
            lote.boletos,
            Configuracao(usuario="robo", senha="senha-de-teste", chance_de_503=0.0),
        )
        monkeypatch.setattr(cli.httpx, "Client", lambda base_url: TestClient(portal))
        resultado = runner.invoke(cli.app, ["rodar", "--itens", "40", "--pasta", str(tmp_path)])
        assert resultado.exit_code == 0, resultado.output
        assert "feitos" in resultado.output
        assert portal.state.portal.efetivadas
