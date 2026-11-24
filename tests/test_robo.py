"""O robô de ponta a ponta contra o portal simulado, por HTTP de verdade
(cliente de teste do Starlette, que é um httpx.Client)."""

from __future__ import annotations

from datetime import date

import pytest
from starlette.testclient import TestClient

from robo_conciliacao.application.conciliacao import conciliar
from robo_conciliacao.application.robo import MAX_TENTATIVAS, Robo
from robo_conciliacao.domain.item import (
    Baixa,
    Estado,
    ExcecaoDeNegocio,
    TransicaoInvalida,
    conferir_transicao,
)
from robo_conciliacao.infrastructure.cliente_portal import ClienteDoPortal
from robo_conciliacao.infrastructure.fila import Fila
from robo_conciliacao.infrastructure.gerador import gerar
from robo_conciliacao.infrastructure.portal import Configuracao, criar_portal
from robo_conciliacao.infrastructure.trava import RoboJaRodando, trava


def _montar(tmp_path, itens=200, config=None):
    lote = gerar(itens)
    app = criar_portal(lote.boletos, config or Configuracao())
    http = TestClient(app)
    portal = ClienteDoPortal(http, "robo", "senha-de-teste")
    fila = Fila(tmp_path / "fila.sqlite")
    fila.carregar(lote.baixas)
    esperas: list[float] = []
    robo = Robo(fila, portal, tmp_path / "robo.lock", dormir=esperas.append)
    return lote, app, fila, portal, robo, esperas


class TestDominio:
    def test_estado_final_nao_volta(self):
        with pytest.raises(TransicaoInvalida):
            conferir_transicao(Estado.feito, Estado.pendente)

    def test_baixa_com_valor_zero_e_recusada(self):
        with pytest.raises(ValueError):
            Baixa("BX1", "123", 0, date(2026, 11, 1))

    def test_gerador_e_reprodutivel(self):
        assert gerar(50).baixas == gerar(50).baixas


class TestFila:
    def test_carga_repetida_nao_duplica(self, tmp_path):
        fila = Fila(tmp_path / "f.sqlite")
        lote = gerar(30)
        assert fila.carregar(lote.baixas) == 30
        assert fila.carregar(lote.baixas) == 0
        assert sum(fila.contagem().values()) == 30

    def test_reserva_nunca_entrega_o_mesmo_item_duas_vezes(self, tmp_path):
        fila = Fila(tmp_path / "f.sqlite")
        fila.carregar(gerar(20).baixas)
        ids = [fila.reservar() for _ in range(25)]
        reservados = [b.id for b in ids if b is not None]
        assert len(reservados) == len(set(reservados)) == 20

    def test_item_preso_de_execucao_que_caiu_volta_para_a_fila(self, tmp_path):
        fila = Fila(tmp_path / "f.sqlite")
        fila.carregar(gerar(5).baixas)
        fila.reservar()
        assert fila.devolver_presos() == 1
        assert fila.contagem()["processando"] == 0


class TestExecucao:
    def test_portal_estavel_baixa_tudo_que_e_valido(self, tmp_path):
        lote, app, fila, _, robo, _ = _montar(tmp_path)
        resumo = robo.executar()
        defeituosos = lote.divergentes | lote.inexistentes
        assert resumo.feitos == len(lote.baixas) - len(defeituosos)
        assert fila.ids_em(Estado.erro_negocio) == defeituosos
        assert len(app.state.portal.efetivadas) == resumo.feitos

    def test_erro_de_negocio_nao_e_repetido(self, tmp_path):
        lote, _, fila, _, robo, esperas = _montar(tmp_path)
        robo.executar()
        for id_item in lote.divergentes:
            assert fila.estado_de(id_item) == (Estado.erro_negocio, 1)
        assert esperas == []

    def test_portal_instavel_termina_com_retentativa_e_sem_baixa_dupla(self, tmp_path):
        config = Configuracao(chance_de_503=0.2, semente=7)
        _lote, app, fila, _, robo, esperas = _montar(tmp_path, itens=150, config=config)
        while fila.contagem()["pendente"]:
            robo.executar()
        contagem = fila.contagem()
        assert contagem["processando"] == 0
        assert esperas, "falha passageira precisa esperar antes de tentar de novo"
        assert esperas == sorted(esperas) or max(esperas) <= 30
        assert len(app.state.portal.efetivadas) == contagem["feito"]

    def test_falha_persistente_vira_erro_de_sistema_depois_do_limite(self, tmp_path):
        config = Configuracao(chance_de_503=1.0)
        _, _, fila, _, robo, _ = _montar(tmp_path, itens=1, config=config)
        for _ in range(MAX_TENTATIVAS):
            robo.executar()
        assert fila.contagem()["erro_sistema"] == 1

    def test_portal_fora_interrompe_a_execucao_sem_queimar_a_fila(self, tmp_path):
        config = Configuracao(chance_de_503=1.0)
        _, _, fila, _, robo, _ = _montar(tmp_path, itens=50, config=config)
        resumo = robo.executar()
        assert resumo.interrompido
        assert resumo.processados == 5
        assert fila.contagem()["pendente"] == 50

    def test_credencial_errada_e_erro_de_negocio(self, tmp_path):
        lote = gerar(3)
        portal = ClienteDoPortal(TestClient(criar_portal(lote.boletos)), "robo", "senha-errada")
        with pytest.raises(ExcecaoDeNegocio):
            portal.baixar(lote.baixas[0])

    def test_repetir_a_baixa_devolve_o_mesmo_recibo(self, tmp_path):
        lote = gerar(5)
        valido = next(b for b in lote.baixas if b.id not in lote.divergentes | lote.inexistentes)
        app = criar_portal(lote.boletos)
        portal = ClienteDoPortal(TestClient(app), "robo", "senha-de-teste")
        assert portal.baixar(valido) == portal.baixar(valido)
        assert len(app.state.portal.efetivadas) == 1


class TestTravaEConciliacao:
    def test_segunda_execucao_ao_mesmo_tempo_e_recusada(self, tmp_path):
        with trava(tmp_path / "r.lock"), pytest.raises(RoboJaRodando), trava(tmp_path / "r.lock"):
            pass

    def test_trava_velha_e_retomada(self, tmp_path):
        arquivo = tmp_path / "r.lock"
        arquivo.write_text("123")
        with trava(arquivo, prazo_s=-1):
            assert arquivo.exists()
        assert not arquivo.exists()

    def test_conciliacao_bate_depois_da_execucao(self, tmp_path):
        lote, _, fila, portal, robo, _ = _montar(tmp_path)
        robo.executar()
        relatorio = conciliar(fila, portal, {b.id: b.nosso_numero for b in lote.baixas})
        assert relatorio.bate
        assert relatorio.enviados == len(lote.baixas)

    def test_conciliacao_acha_feito_sem_baixa_no_portal(self, tmp_path):
        lote, app, fila, portal, robo, _ = _montar(tmp_path)
        robo.executar()
        perdido = next(iter(fila.ids_em(Estado.feito)))
        nosso = next(b.nosso_numero for b in lote.baixas if b.id == perdido)
        del app.state.portal.efetivadas[nosso]
        relatorio = conciliar(fila, portal, {b.id: b.nosso_numero for b in lote.baixas})
        assert not relatorio.bate
        assert relatorio.feito_sem_baixa_no_portal == [perdido]
