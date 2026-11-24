"""O lado do robô que fala com o portal.

Traduz o que o portal devolve em três saídas, e é aqui que mora a parte mais
importante de um robô:

* recibo: a baixa foi efetivada (ou já estava, se foi repetida);
* `ExcecaoDeNegocio`: o portal disse que o dado está errado. Vale até quando o
  código HTTP é 200, porque o portal legado responde 200 com erro no corpo;
* `ExcecaoDeSistema`: timeout, conexão, 429 e 5xx. Passageiro.

A chave de idempotência é o próprio id do item: se o robô cair depois de o
portal efetivar e antes de gravar "feito", a nova tentativa manda a mesma
chave, e o portal devolve o recibo de antes em vez de baixar duas vezes.
"""

from __future__ import annotations

from typing import Any

import httpx

from robo_conciliacao.domain.item import Baixa, ExcecaoDeNegocio, ExcecaoDeSistema

TIMEOUT = httpx.Timeout(10.0, connect=5.0)
CODIGOS_PASSAGEIROS = frozenset({408, 429, 500, 502, 503, 504})


class ClienteDoPortal:
    def __init__(self, http: httpx.Client, usuario: str, senha: str) -> None:
        self._http = http
        self._usuario = usuario
        self._senha = senha
        self._logado = False

    def _login(self) -> None:
        resposta = self._chamar(
            "POST", "/login", data={"usuario": self._usuario, "senha": self._senha}
        )
        if resposta.status_code == 401:
            # Credencial errada não melhora tentando de novo, e tentar de novo
            # pode bloquear o usuário do robô.
            raise ExcecaoDeNegocio("credencial do robô recusada pelo portal")
        self._logado = True

    def _chamar(self, metodo: str, caminho: str, **kwargs: Any) -> httpx.Response:
        try:
            resposta = self._http.request(metodo, caminho, timeout=TIMEOUT, **kwargs)
        except (httpx.TimeoutException, httpx.TransportError) as erro:
            raise ExcecaoDeSistema(f"portal sem resposta: {type(erro).__name__}") from erro
        if resposta.status_code in CODIGOS_PASSAGEIROS:
            raise ExcecaoDeSistema(f"portal respondeu {resposta.status_code}")
        return resposta

    def baixar(self, baixa: Baixa) -> str:
        if not self._logado:
            self._login()
        corpo = {
            "nosso_numero": baixa.nosso_numero,
            "valor_centavos": baixa.valor_centavos,
            "pago_em": baixa.pago_em.isoformat(),
        }
        resposta = self._chamar(
            "POST", "/baixas", json=corpo, headers={"Idempotency-Key": baixa.id}
        )
        if resposta.status_code == 401:
            # Sessão expirou: entra de novo e trata como passageiro.
            self._logado = False
            raise ExcecaoDeSistema("sessão expirada")
        dados = resposta.json()
        if resposta.status_code == 200 and dados.get("status") == "ok":
            return str(dados["recibo"])
        raise ExcecaoDeNegocio(
            str(dados.get("codigo") or dados.get("mensagem") or "erro sem código")
        )

    def foi_baixada(self, nosso_numero: str) -> bool:
        if not self._logado:
            self._login()
        resposta = self._chamar("GET", f"/baixas/{nosso_numero}")
        return bool(resposta.json().get("baixada"))
