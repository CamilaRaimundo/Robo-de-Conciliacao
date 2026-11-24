"""Portal legado simulado: o sistema onde o robô dá baixa.

Imita os defeitos de sistema antigo que todo robô enfrenta:

* login por formulário que devolve cookie de sessão;
* **HTTP 200 com erro no corpo** (`{"status": "erro", ...}`), em vez de código
  de erro: o robô que só olha o código acha que deu certo;
* falha passageira (503) e lentidão, sorteadas com semente;
* limite de taxa (429);
* regra de negócio: valor divergente do boleto e boleto inexistente.

Também guarda as baixas efetivadas, para a conciliação conferir no fim. Não é
para produção: existe para o robô ser testado contra algo que falha como um
sistema real falha.
"""

from __future__ import annotations

import random
import secrets
import time
from dataclasses import dataclass, field

from fastapi import Cookie, FastAPI, Form, Header, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field


@dataclass
class Configuracao:
    usuario: str = "robo"
    senha: str = "senha-de-teste"
    chance_de_503: float = 0.0
    chance_de_lentidao: float = 0.0
    atraso_s: float = 0.0
    limite_por_minuto: int = 10_000
    semente: int = 20261016


@dataclass
class Estado:
    boletos: dict[str, int] = field(default_factory=dict)
    efetivadas: dict[str, str] = field(default_factory=dict)
    sessoes: set[str] = field(default_factory=set)
    chamadas: list[float] = field(default_factory=list)


class PedidoDeBaixa(BaseModel):
    model_config = ConfigDict(extra="forbid")

    nosso_numero: str = Field(pattern=r"^\d{8,20}$")
    valor_centavos: int = Field(gt=0, le=10_000_000_00)
    pago_em: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


def criar_portal(boletos: dict[str, int], config: Configuracao | None = None) -> FastAPI:
    config = config or Configuracao()
    estado = Estado(boletos=dict(boletos))
    sorteio = random.Random(config.semente)
    app = FastAPI(title="Portal legado (simulado)", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.portal = estado

    def _instavel() -> JSONResponse | None:
        agora = time.monotonic()
        estado.chamadas[:] = [t for t in estado.chamadas if agora - t < 60]
        estado.chamadas.append(agora)
        if len(estado.chamadas) > config.limite_por_minuto:
            return JSONResponse(
                {"detalhe": "limite"}, status_code=429, headers={"Retry-After": "1"}
            )
        if sorteio.random() < config.chance_de_503:
            return JSONResponse({"detalhe": "indisponível"}, status_code=503)
        if sorteio.random() < config.chance_de_lentidao:
            time.sleep(config.atraso_s)
        return None

    @app.post("/login")
    def login(response: Response, usuario: str = Form(), senha: str = Form()) -> dict[str, str]:
        if not (
            secrets.compare_digest(usuario, config.usuario)
            and secrets.compare_digest(senha, config.senha)
        ):
            response.status_code = 401
            return {"status": "erro", "mensagem": "credencial inválida"}
        sessao = secrets.token_urlsafe(24)
        estado.sessoes.add(sessao)
        response.set_cookie("sessao", sessao, httponly=True, samesite="strict")
        return {"status": "ok"}

    @app.post("/baixas", response_model=None)
    def baixar(
        pedido: PedidoDeBaixa,
        sessao: str | None = Cookie(default=None),
        chave_de_idempotencia: str | None = Header(default=None, alias="Idempotency-Key"),
    ) -> dict[str, str] | JSONResponse:
        if sessao not in estado.sessoes:
            return JSONResponse({"status": "erro", "mensagem": "sessão expirada"}, status_code=401)
        if not chave_de_idempotencia:
            return JSONResponse(
                {"status": "erro", "mensagem": "falta Idempotency-Key"}, status_code=400
            )
        falha = _instavel()
        if falha is not None:
            return falha
        if pedido.nosso_numero in estado.efetivadas:
            # Repetição da mesma baixa: o sistema devolve o recibo de antes.
            return {
                "status": "ok",
                "recibo": estado.efetivadas[pedido.nosso_numero],
                "repetida": "sim",
            }
        valor = estado.boletos.get(pedido.nosso_numero)
        if valor is None:
            return {
                "status": "erro",
                "codigo": "BOLETO_INEXISTENTE",
                "mensagem": "boleto não encontrado",
            }
        if valor != pedido.valor_centavos:
            return {
                "status": "erro",
                "codigo": "VALOR_DIVERGENTE",
                "mensagem": "valor diferente do boleto",
            }
        recibo = f"R{len(estado.efetivadas) + 1:08d}"
        estado.efetivadas[pedido.nosso_numero] = recibo
        return {"status": "ok", "recibo": recibo}

    @app.get("/baixas/{nosso_numero}")
    def consultar(nosso_numero: str, sessao: str | None = Cookie(default=None)) -> JSONResponse:
        if sessao not in estado.sessoes:
            return JSONResponse({"status": "erro", "mensagem": "sessão expirada"}, status_code=401)
        recibo = estado.efetivadas.get(nosso_numero)
        return JSONResponse({"status": "ok", "baixada": recibo is not None, "recibo": recibo})

    return app
