# Robô de Conciliação (RPA)

[![CI](https://github.com/CamilaRaimundo/Robo-de-Conciliacao/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/CamilaRaimundo/Robo-de-Conciliacao/actions/workflows/ci.yml)

Parte do [Portfólio de Ciência de Dados](https://github.com/CamilaRaimundo/Portfolio-Ciencia-de-Dados) de Camila Pereira Raimundo. Site do projeto: [robo-de-conciliacao.vercel.app](https://robo-de-conciliacao.vercel.app).

Um robô que dá baixa em boletos pagos num portal legado e confere no fim se o
que ele acha que fez está mesmo no sistema. Desenhado como os robôs de
produção do UiPath (REFramework e Orchestrator Queues), mas em Python e por
HTTP, para rodar e ser testado em qualquer máquina.

> **Dados simulados.** O lote de baixas e o portal são gerados com semente. O
> portal imita os defeitos de sistema antigo: login com sessão, **HTTP 200 com
> erro no corpo**, falha 503, lentidão e limite de taxa.

![A conciliação no fim confere o portal contra a fila: cada baixa feita aparece uma vez.](docs/resultado.png)

## Por que este projeto existe

RPA e integração são a minha área de trabalho hoje, e as vagas da área pedem o
que separa robô de produção de gravação de tela: fila com estado, diferença
entre exceção de negócio e de sistema, retomada sem duplicar, monitoramento e
conciliação. Este projeto mostra cada uma dessas peças com teste.

## O que está medido

2.000 baixas, portal falhando 10% das chamadas, semente 20261016. Os números
saem de `resultados/resultados.json`.

| Resultado | Itens |
| --- | ---: |
| Baixas feitas pelo robô | 1.843 |
| Efetivadas no portal | 1.843 |
| Erro de negócio (vai para uma pessoa) | 157 |
| Erro de sistema (esgotou as tentativas) | 0 |
| Execuções do robô | 1 |

Os 157 erros de negócio são **exatamente** os defeitos injetados no lote: 92
valores diferentes do boleto e 65 boletos que o portal não conhece. Nenhuma
baixa válida virou erro por causa da instabilidade do portal, e a conciliação
bate item a item.

## Como funciona

```mermaid
flowchart LR
    I[Init<br/>trava e devolve<br/>itens presos] --> G[Get<br/>reserva o próximo<br/>com menos tentativas]
    G --> P[Process<br/>baixa no portal]
    P -- recibo --> F[feito]
    P -- dado errado --> N[erro de negócio]
    P -- 503, 429, timeout --> S{tentativas<br/>< 3?}
    S -- sim --> V[volta para a fila<br/>com espera crescente]
    S -- não --> E[erro de sistema]
    V --> G
    F --> G
    N --> G
    G -- fila vazia --> C[conciliação:<br/>feito x efetivado]
```

| Peça | O que resolve |
| --- | --- |
| Fila em SQLite com `UPDATE ... RETURNING` | reserva atômica: dois robôs nunca pegam o mesmo item |
| Carga com `INSERT OR IGNORE` | carregar o mesmo lote duas vezes não duplica |
| Máquina de estados conferida | item `feito` nunca volta a `pendente` |
| Exceção de negócio x de sistema | dado errado não é repetido; falha passageira é |
| Menos tentativas primeiro | com o portal fora, o robô para depois de 5 falhas em itens diferentes, sem queimar as tentativas de um item só |
| Chave de idempotência = id do item | se o robô cair depois do portal efetivar, a nova tentativa recebe o recibo de antes |
| HTTP 200 com erro no corpo tratado | o robô olha o corpo, não só o código |
| Trava com `O_EXCL` | agendador e pessoa não rodam o robô ao mesmo tempo |
| Conciliação | sucesso na fila não é sucesso no sistema: confere item a item |

## Observabilidade

Cada execução grava, pelo módulo comum, o id no log e as métricas em `.prom`:
itens por estado. O alerta de "não rodou" e o de rejeição alta valem para o
robô como para os pipelines ([observabilidade](https://github.com/CamilaRaimundo/Portfolio-Ciencia-de-Dados/blob/main/observabilidade/README.md)).
O log de evidência leva o id do item e o motivo, nunca o valor nem o documento.

## Como rodar

```bash
uv sync --all-groups

uv run python -m robo_conciliacao demonstrar          # tudo no processo, grava os resultados

# por HTTP de verdade, em dois terminais
export ROBO_USUARIO=robo ROBO_SENHA="uma-senha-longa"
uv run python -m robo_conciliacao portal              # portal simulado em 127.0.0.1:8100
uv run python -m robo_conciliacao rodar               # o robô contra ele
```

## Como testar

```bash
uv run pytest
```

23 testes, 94,93% de cobertura de linha e de ramo: máquina de estados, carga
idempotente, reserva sem item duplicado, item preso devolvido, portal estável
e instável, erro de negócio sem retentativa, erro de sistema depois do limite,
interrupção com o portal fora, credencial errada, recibo repetido na baixa
repetida, trava, conciliação que bate e que acha baixa perdida, e a linha de
comando inteira (credencial só pelo ambiente, portal só em 127.0.0.1).

## Segurança

- Credencial do robô só no ambiente; o portal compara usuário e senha em tempo
  constante e usa cookie de sessão `HttpOnly` e `SameSite=Strict`.
- Corpo da baixa validado por esquema fechado (`extra="forbid"`), com faixa de
  valor e formato de número.
- Portal e robô em `127.0.0.1`; nada exposto na rede.
- Dinheiro em centavos inteiros.

## Limites

- O portal é simulado. Robô de tela (Playwright, UiPath) teria seletor e espera
  por elemento no lugar das chamadas HTTP; a fila, os estados e a conciliação
  seriam os mesmos.
- A fila em SQLite atende um robô por máquina. Com vários robôs em máquinas
  diferentes, a fila iria para o Orchestrator ou para um banco servidor.
